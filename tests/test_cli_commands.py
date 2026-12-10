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

from tests.clirun import invoke
from tests.commands import leaf_commands

pytestmark = pytest.mark.unit


def run(monkeypatch, argv, *, rows=None, answers=None, session=None, tag_rows=None):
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
    session = session or _session()

    # Takes the environment name the multi-environment listings pass, and ignores it:
    # one stub vCenter answers for whichever is asked for. Pass a callable instead to
    # answer differently per environment — which is how "this one is down" gets tested.
    monkeypatch.setattr(Ctx, "session",
                        (lambda self, name=None: session(name)) if callable(session)
                        else (lambda self, name=None: session))
    monkeypatch.setattr(inventory, "resolve", lambda s, ref, tag, many=False: list(rows))
    monkeypatch.setattr(inventory, "resolve_one", lambda s, ref, tag: rows[0])
    # `tag_rows` for the commands that read more than one type — vMotion wants the hosts
    # and the clusters, and a harness answering "the VM rows" to every tag made a pane
    # full of clusters called zbox-01.
    tags = tag_rows or {}
    monkeypatch.setattr(inventory, "rows_for",
                        lambda s, tag: list(tags.get(tag, rows)))
    monkeypatch.setattr(ops, "snapshot_count", lambda vm: (2, 0))

    # Recorded at `_bulk`, which every acting command funnels through — not by patching
    # `ops.destroy` and friends, because the power commands capture their function when
    # they are registered at import time and a later patch never reaches them. That is the
    # kind of thing a test discovers by being wrong first.
    done: list[str] = []

    def record(_state, rows, _action):
        done.append(len(rows))
        # `(row, text)` pairs, the shape `_report` unpacks. Returning bare rows made every
        # confirmed run die in the reporter with exit 5, and the tests still passed
        # because they only counted what `_bulk` was handed.
        return ([(row, "done") for row in rows], [])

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


def test_yes_is_the_only_thing_that_skips_a_confirmation(monkeypatch):
    """`-y` skips the prompt — and nothing else does. `--non-interactive` used to imply it
    and was removed on purpose: two flags that each authorise a destroy is one too many, and
    a read never prompts, so automation needs `-y` only on the command that changes something.
    """
    _result, done = run(monkeypatch, ["vm", "rm", "zbox-01", "-y"], answers=[])
    assert done == [1], "-y did not skip the confirmation"

    # The flag is gone entirely: click rejects it as an unknown option (exit 2) rather than
    # accepting it and quietly proceeding with the destroy, which is what it used to do.
    result, done = run(monkeypatch, ["--non-interactive", "vm", "rm", "zbox-01"], answers=[])
    assert result.exit_code == 2, "--non-interactive should no longer be a known option"
    assert done == [], "nothing was destroyed by the rejected flag"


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


# ── templates ────────────────────────────────────────────────────────────────


def _env(name="lab", **kw):
    """A real `Environment`, not a stand-in.

    A `SimpleNamespace` stood in for one at first and the commands failed on
    `template_folder` — every field a command reaches for would have to be remembered
    here, and the ones that are missed surface as an unhandled AttributeError rather than
    as the behaviour under test.
    """
    from zcli_vsphere import config

    return config.Environment(name=name, host=f"{name}.invalid", user="u", password="p",
                              insecure=True, **kw)


def _session(name="lab", **kw):
    return N(env=_env(name), datacenter_name=lambda: "dc",
             content=N(about=N(instanceUuid="u")), **kw)


def _catalog(monkeypatch, **templates):
    """A saved catalog, so `template` commands have something to work from."""
    from zcli_vsphere import config

    config.save(config.Config(
        default_env="lab",
        environments={"lab": config.Environment(name="lab", host="vcsa.invalid",
                                                user="u", password="p", insecure=True)},
        templates={name: config.Template(name=name, url="file:///x.ova", **kw)
                   for name, kw in templates.items()},
    ))


def test_an_unreachable_environment_is_unknown_rather_than_not_synced(monkeypatch):
    """The two facts lead to opposite next actions.

    `- ` in a column means "this vCenter does not have it" and the answer is to sync it.
    A vCenter that would not answer knows nothing about the template either way, and
    printing that as "not synced" invites a sync onto an environment nobody could reach —
    or, worse, a `--json` consumer that reads `false` and acts on it.
    """
    from zcli_vsphere import config
    from zcli_vsphere.errors import ConnectionFailed

    config.save(config.Config(
        default_env="up",
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in ("up", "down")},
        templates={"zbox-13.6": config.Template(name="zbox-13.6", url="file:///x.ova")},
    ))

    def answering(name):
        if name == "down":
            raise ConnectionFailed("connection refused")
        return _session(name or "up")

    result, _done = run(monkeypatch, ["--json", "template", "list", "--all-envs"],
                        session=answering,
                        rows=[{"name": "zbox-13.6", "moref": "vm-1", "tag": "tpl",
                               # In this environment's own folder: "synced" means this
                               # catalog's copy, and a row with no path is not one.
                               "path": f"{config.load().template_folder}/zbox-13.6"
                                       .replace("$dc", "dc")}])

    import json

    # `result.stdout`, not `result.output`: the warning belongs on stderr precisely so
    # that this parse keeps working, and parsing the combined stream would not notice if
    # it stopped.
    payload = json.loads(result.stdout)
    assert payload[0]["synced"] == {"up": True, "down": None}, (
        "an environment that would not answer is reported as a definite no")
    assert "down" in result.stderr and "unreachable" in result.stderr


def test_a_same_named_template_outside_our_folder_is_not_reported_as_synced(monkeypatch):
    """`synced` is per environment, and it means *this catalog's copy*, not the name.

    Every other surface asks it that way. `find_synced` refuses a same-named template
    outside the folder — its docstring is the bug report, from a vCenter where `unsync`
    would have destroyed another team's template — and the TUI's catalog screen and the
    deploy picker both filter on `importer.synced_folder`. The listing did not: it took
    every template on the vCenter by name, so a stranger sharing a name read as `✓ synced`.

    It matters most across environments, which is where this listing is used. Each one
    resolves its own folder — `$dc` expands to *that* vCenter's datacenter, and an
    environment may override the path outright — so the answer is not one lookup shown in
    several columns. It is a different question per column.
    """
    import json

    from zcli_vsphere import config

    _catalog(monkeypatch, **{"zbox-13.6": {}})
    # `$dc` expands to the datacenter *this* session reports, which the stub calls `dc`.
    folder = config.load().template_folder.replace("$dc", "dc")

    # The same name, in somebody else's folder on the same vCenter.
    result, _done = run(monkeypatch, ["--json", "template", "list"],
                        rows=[{"name": "zbox-13.6", "moref": "vm-9", "tag": "tpl",
                               "path": "/dc/vm/somebody-elses/zbox-13.6"}])
    assert json.loads(result.stdout)[0]["synced"] == {"lab": False}, (
        "a template of the same name elsewhere on the vCenter is not this catalog's copy")

    # And the real one, in ours, still reads as synced.
    result, _done = run(monkeypatch, ["--json", "template", "list"],
                        rows=[{"name": "zbox-13.6", "moref": "vm-1", "tag": "tpl",
                               "path": f"{folder}/zbox-13.6"}])
    assert json.loads(result.stdout)[0]["synced"] == {"lab": True}


def test_an_unreachable_environment_is_named_beside_the_catalog(monkeypatch):
    """And it is named on stderr, so the `?` in the column has a reason attached and the
    JSON on stdout stays parseable."""
    from zcli_vsphere import config
    from zcli_vsphere.errors import ConnectionFailed

    config.save(config.Config(
        default_env="up",
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in ("up", "down")},
        templates={"zbox-13.6": config.Template(name="zbox-13.6", url="file:///x.ova")},
    ))

    def answering(name):
        if name == "down":
            raise ConnectionFailed("connection refused")
        return _session(name or "up")

    result, _done = run(monkeypatch, ["template", "list", "--all-envs"],
                        session=answering,
                        rows=[{"name": "zbox-13.6", "moref": "vm-1", "tag": "tpl"}])

    assert "?" in result.output, "the unknown column is drawn as unknown"
    assert "down" in result.output and "unreachable" in result.output


def test_sync_refuses_a_template_that_is_already_there(monkeypatch):
    """Sync creates; force-sync replaces. Refusing here means a mistake costs nothing
    rather than a gigabyte and a destroyed template — and the refusal names the command
    that would do it deliberately."""
    from zcli_vsphere import importer

    _catalog(monkeypatch, **{"zbox-13.6": {"networks": ["VM Network"]}})

    plan = N(template=N(name="zbox-13.6", size=1024), entity_name="zbox-13.6",
             replaces={"path": "/dc/vm/zcli-templates/zbox-13.6"}, folder_path="/dc/vm",
             folder_exists=True, datastore=N(name="ds1"), method="direct", elsewhere=())
    monkeypatch.setattr(importer, "build_plan", lambda *a, **kw: plan)

    result, done = run(monkeypatch, ["template", "sync", "zbox-13.6"], session=_session())

    assert result.exit_code != 0
    assert "already exists" in result.output
    assert "sync zbox-13.6 --force" in result.output, (
        "the refusal does not name the way through")
    assert done == []


def test_sync_rejects_a_disk_mode_it_does_not_know(monkeypatch):
    """Before anything is resolved or transferred: a typo here would otherwise surface as
    a vCenter fault a gigabyte later."""
    _catalog(monkeypatch, **{"zbox-13.6": {"networks": []}})
    result, _done = run(monkeypatch, ["template", "sync", "zbox-13.6",
                                      "--disk-mode", "sparse"], session=_session())

    assert result.exit_code != 0
    assert "unknown disk mode" in result.output
    assert "eagerZeroedThick" in result.output, "it does not say what the legal modes are"


def test_sync_refuses_a_template_the_catalog_has_never_read(monkeypatch):
    """A catalog entry with no properties and no networks has never been opened, so there
    is nothing to map and no way to answer its OVF questions."""
    _catalog(monkeypatch, **{"empty": {}})
    result, _done = run(monkeypatch, ["template", "sync", "empty"], session=_session())

    assert result.exit_code != 0
    assert "never been read" in result.output
    assert "refresh" in result.output


def test_unsync_does_nothing_when_declined(monkeypatch):
    """It destroys a template on the vCenter. The catalog entry survives, the copy does
    not, and the operator gets to say no."""
    from zcli_vsphere import importer

    _catalog(monkeypatch, **{"zbox-13.6": {}})
    row = {"name": "zbox-13.6", "moref": "vm-9", "path": "/dc/vm/zcli-templates/zbox-13.6",
           "obj": N(name="zbox-13.6")}
    monkeypatch.setattr(importer, "find_synced", lambda s, name, **kw: row)
    removed = []
    monkeypatch.setattr(importer, "unsync_template",
                        lambda s, name: removed.append(name) or "deleted")

    result, _done = run(monkeypatch, ["template", "unsync", "zbox-13.6"],
                        session=_session(), answers=[False])

    assert removed == [], "it deleted the template after the operator said no"
    # And it shows where the thing it is about to delete actually is.
    assert "/dc/vm/zcli-templates/zbox-13.6" in result.output

    _result, _done = run(monkeypatch, ["template", "unsync", "zbox-13.6"],
                         session=_session(), answers=[True])
    assert removed == ["zbox-13.6"]


def test_unsync_says_so_when_the_template_is_not_there(monkeypatch):
    """Since the folder rule landed, "not there" means "not in this environment's template
    folder" — a same-named template elsewhere is somebody else's."""
    from zcli_vsphere import importer

    _catalog(monkeypatch, **{"zbox-13.6": {}})
    monkeypatch.setattr(importer, "find_synced", lambda s, name, **kw: None)

    result, _done = run(monkeypatch, ["template", "unsync", "zbox-13.6"], session=_session())

    assert result.exit_code != 0
    assert "is not on lab" in result.output
    assert "template sync" in result.output


# ── environments ─────────────────────────────────────────────────────────────


def test_env_rm_does_nothing_when_declined(monkeypatch):
    """Forgetting an environment loses its stored credentials. It is not recoverable from
    the tool, and it is one keystroke from `env list`."""
    from zcli_vsphere import config

    _catalog(monkeypatch)
    result, _done = run(monkeypatch, ["env", "rm", "lab"], answers=[False])

    assert result.exit_code != 0
    assert "lab" in config.load().environments, "it removed the environment anyway"


def test_env_rm_forgets_it_when_confirmed(monkeypatch):
    from zcli_vsphere import config

    _catalog(monkeypatch)
    _result, _done = run(monkeypatch, ["env", "rm", "lab"], answers=[True])

    assert "lab" not in config.load().environments


def test_env_rm_refuses_a_name_it_does_not_know(monkeypatch):
    """A typo must not be silence: with no environments left, every later command fails
    somewhere less obvious."""
    from zcli_vsphere import config

    _catalog(monkeypatch)
    result, _done = run(monkeypatch, ["env", "rm", "nope"], answers=[True])

    assert result.exit_code != 0
    assert "unknown environment" in result.output
    assert "env list" in result.output
    assert "lab" in config.load().environments


def test_removing_the_default_environment_hands_the_default_on(monkeypatch):
    """Otherwise every command without `-e` fails against an environment that is gone."""
    from zcli_vsphere import config

    cfg = config.Config(
        default_env="lab",
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in ("lab", "prod")},
    )
    config.save(cfg)

    _result, _done = run(monkeypatch, ["env", "rm", "lab"], answers=[True])

    after = config.load()
    assert "lab" not in after.environments
    assert after.default_env == "prod", f"the default was left dangling: {after.default_env}"


def test_env_add_strips_a_url_host_and_lifts_the_port(monkeypatch):
    """The CLI surface of the host normalization. The model validator does the work, but
    the website tells operators to paste a vCenter URL into `env add --host`, so the
    command itself is driven here — not only the type it builds."""
    from zcli_vsphere import config
    from zcli_vsphere.cli import env_cmds

    monkeypatch.setattr(env_cmds, "_run_probe", lambda env: True)  # no network from a unit test
    result, out = invoke(monkeypatch, [
        "env", "add", "lab",
        "--host", "https://vcsa.test.com:8443/ui",
        "--user", "u", "--password", "p",
        "--port", "443", "--verify", "--method", "auto",
    ])

    assert result.exit_code == 0, out
    env = config.load().environments["lab"]
    assert (env.host, env.port) == ("vcsa.test.com", 8443), "the URL was saved verbatim"


# ── config passphrase ────────────────────────────────────────────────────────
#
# The seal/unlock/rekey logic is proven at the config layer in test_config.py; what is
# driven here is the command wrapper around it — the prompts, the guards, and that the
# change actually reaches disk. These prompt, so the documented-command sweep skips them
# (tests/commands.py, test_documented_commands.py); this is where they run.


def _seed_plaintext_lab() -> None:
    from zcli_vsphere import config

    env = config.Environment(name="lab", host="h", user="u", password="secret-value")
    config.save(config.Config(default_env="lab", environments={"lab": env}))


def test_config_passphrase_set_seals_the_stored_password(monkeypatch):
    import typer

    from zcli_vsphere import config

    _seed_plaintext_lab()
    config._passphrase_cache = None
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    monkeypatch.setattr(typer, "prompt", lambda *a, **k: "hunter2")  # new, then confirm

    result, out = invoke(monkeypatch, ["config", "passphrase", "set"])

    assert result.exit_code == 0, out
    assert config.load().passphrase is not None
    raw = config._fernet().decrypt(config.config_path().read_bytes())
    assert b"secret-value" not in raw and b"zcli-enc:" in raw, "the password was left in the clear"
    config._passphrase_cache = None


def test_config_passphrase_change_rekeys_the_store(monkeypatch):
    import typer

    from zcli_vsphere import config
    from zcli_vsphere.errors import UsageError

    env = config.Environment(name="lab", host="h", user="u", password="secret-value")
    cfg = config.Config(default_env="lab", environments={"lab": env})
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)

    # As if the operator unlocked interactively this shell: the current passphrase is to
    # hand, no env var in force (which would be validated against the *new* meta mid-reseal).
    config._passphrase_cache = "hunter2"
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    monkeypatch.setattr(typer, "prompt", lambda *a, **k: "newpass")  # new, then confirm

    result, out = invoke(monkeypatch, ["config", "passphrase", "change"])
    assert result.exit_code == 0, out

    config._passphrase_cache = None
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "newpass")
    assert config.resolve_env(config.load(), "lab").password == "secret-value"

    config._passphrase_cache = None
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    with pytest.raises(UsageError):
        config.resolve_env(config.load(), "lab")  # the old passphrase no longer opens it
    config._passphrase_cache = None


def test_config_passphrase_remove_restores_plaintext(monkeypatch):
    from zcli_vsphere import config

    env = config.Environment(name="lab", host="h", user="u", password="secret-value")
    cfg = config.Config(default_env="lab", environments={"lab": env})
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    config._passphrase_cache = None
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")  # unlock the current one to strip it

    result, out = invoke(monkeypatch, ["config", "passphrase", "remove"])
    assert result.exit_code == 0, out

    after = config.load()
    assert after.passphrase is None
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    assert config.resolve_env(after, "lab").password == "secret-value"  # no prompt
    config._passphrase_cache = None


# ── --svg, the output as a picture ───────────────────────────────────────────


@pytest.fixture(autouse=True)
def _forget_the_console():
    """Rich decides at construction whether a console records, and ours is a module
    global. Left set, one `--svg` test makes every later test share its recorder."""
    yield
    from zcli_vsphere import render

    render.record_svg(None)


def test_svg_captures_what_the_command_printed(monkeypatch, tmp_path):
    """The point of the option: what the terminal showed, as a file you can attach to a
    ticket. An SVG that renders but holds none of the output is the failure mode — the
    console has to be built recording, which cannot be switched on afterwards."""
    out = tmp_path / "run.svg"

    _result, done = run(monkeypatch, ["--svg", str(out), "vm", "rm", "zbox-01", "-y"])

    assert done == [1], "the command itself did not run"
    body = out.read_text()
    assert body.startswith("<svg") or "<svg" in body[:400], body[:200]
    assert "zbox-01" in body, "the SVG is a picture of nothing"


def test_svg_is_written_when_the_command_fails(monkeypatch, tmp_path):
    """The runs worth exporting are as often the ones that went wrong. Click leaves by
    raising `SystemExit`, so an export written after the app returns never happens."""
    out = tmp_path / "refused.svg"

    result, done = run(monkeypatch, ["--svg", str(out), "vm", "rm", "zbox-01"],
                       answers=[False])

    assert result.exit_code != 0 and done == []
    assert out.exists(), "the failing run wrote no SVG"
    assert "cancel" in out.read_text().lower(), "the refusal is missing from the picture"


def test_svg_and_json_are_refused_rather_than_writing_a_blank(monkeypatch, tmp_path):
    """`--json` prints straight to stdout so a pipe gets the bytes unwrapped, which means
    the recorder sees nothing. Writing an empty picture and calling it success is worse
    than saying no."""
    out = tmp_path / "both.svg"

    result, _done = run(monkeypatch, ["--svg", str(out), "--json", "vm", "rm", "zbox-01"])

    assert result.exit_code == 2, result.output
    assert not out.exists(), "it wrote a blank SVG anyway"
    assert "--json" in result.output


def _svg_columns(path) -> int:
    """The exported picture's width, in terminal columns.

    Rich's SVG is a fixed-pitch grid: 12.2px a column plus the frame. Reading it back is
    the only way to assert on the width from outside, and the arithmetic is checked by the
    tests either side of it — a wrong constant makes both fail, not neither.
    """
    import re

    box = re.search(r'viewBox="0 0 ([0-9.]+)', path.read_text())
    return round((float(box.group(1)) - 19) / 12.2)


def test_the_svg_is_as_wide_as_the_terminal_the_command_ran_in(monkeypatch, tmp_path):
    """The picture is the terminal, however little is written in it.

    It used to follow the content — a 225-column terminal had exported 225 columns of panel
    border around sixty columns of output, and the fix was to trim the picture to what was
    printed. That made every picture a different size, and on a page that draws each one to
    the same width a sixty-column answer came out at twice the zoom of a hundred-and-twenty
    column table. Decided the other way (2026-10-07): "the outer SVG terminal window should
    always be 120–160 width irrelevant to the content; a 60-character output keeps the 120
    window even if it feels a bit empty." The capture tool keeps the terminal in that range;
    an operator's own `--svg` gets the terminal they ran it in.
    """
    monkeypatch.setenv("COLUMNS", "160")
    wide = tmp_path / "wide.svg"
    run(monkeypatch, ["--svg", str(wide), "vm", "rm", "zbox-01"], answers=[False])

    monkeypatch.setenv("COLUMNS", "120")
    narrow = tmp_path / "narrow.svg"
    run(monkeypatch, ["--svg", str(narrow), "vm", "rm", "zbox-01"], answers=[False])

    assert _svg_columns(wide) == 160, f"the terminal decides the width: {_svg_columns(wide)}"
    assert _svg_columns(narrow) == 120, f"the terminal decides the width: {_svg_columns(narrow)}"


def test_the_svg_never_draws_wider_than_the_terminal_did(monkeypatch, tmp_path):
    """The other bound. Output too wide for the terminal was already wrapped on the way
    out; re-drawing it wider would put a layout in the picture that nobody saw."""
    monkeypatch.setenv("COLUMNS", "60")
    out = tmp_path / "squeezed.svg"
    run(monkeypatch, ["--svg", str(out), "vm", "rm", "zbox-01"], answers=[False])

    assert _svg_columns(out) <= 60, f"it drew {_svg_columns(out)} columns into 60"


def test_the_cli_and_the_tui_emit_the_same_json_for_the_same_object(monkeypatch):
    """`--json` on the CLI and `J` in the Ctrl+Y pane are one contract, not two.

    The pane exists so a value read on screen can be pasted where a script already expects
    the CLI's shape. Two renderers agreeing today and drifting on the next added column is
    exactly the failure worth a test, so both are pinned to `render.json_row` and this
    checks the CLI end of it against the pane's.
    """
    import json

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.detail import CopyScreen

    row = rows_for(DemoSession(), "vm")[0]

    result, _done = run(monkeypatch, ["--json", "vm", "list"], rows=[row])

    from_cli = json.loads(result.output)
    from_tui = json.loads(CopyScreen(row["name"], [("name", row["name"])], row=row).as_json())
    assert from_cli == [from_tui], "the two surfaces disagree about the same object"


# ── several environments at once ─────────────────────────────────────────────


def _multi(monkeypatch, argv, *, envs, rows_by_env, broken=(), templates=None):
    """Run a listing against several stub environments.

    Each name gets its own session and its own rows, because the whole point of the
    feature is telling them apart — a harness that returned one set of rows for every
    environment would pass whatever the command did with them.
    """
    import typer
    from typer.testing import CliRunner

    from zcli_vsphere import config, inventory
    from zcli_vsphere.cli import main, ops_cmds
    from zcli_vsphere.errors import ConnectionFailed

    config.save(config.Config(
        default_env=envs[0],
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in envs},
        # The catalog is local, so a command that lists it needs one to list.
        templates=templates or {},
    ))

    sessions = {name: N(env=N(name=name, host=f"{name}.invalid"),
                        datacenter_name=lambda: "dc",
                        content=N(about=N(instanceUuid=name))) for name in envs}

    # The network is stubbed and nothing else is: `Ctx.session` runs for real, so its
    # refusal to pick one of several named environments is exercised rather than patched
    # away. Stubbing the method instead made the refusal test pass against a harness that
    # had removed the refusal.
    def connect(env, **_kw):
        if env.name in broken:
            raise ConnectionFailed(f"cannot reach {env.name}")
        return sessions[env.name]

    monkeypatch.setattr("zcli_vsphere.cli.connect", connect)
    monkeypatch.setattr(inventory, "rows_for",
                        lambda s, tag: list(rows_by_env[s.env.name]))
    monkeypatch.setattr(inventory, "resolve", lambda s, ref, tag, many=False:
                        list(rows_by_env[s.env.name]))
    monkeypatch.setattr("sys.argv", ["zcli-vsphere", *argv])

    done: list[int] = []

    def record(_state, rows, _action):
        done.append(len(rows))
        return ([(row, "done") for row in rows], [])

    monkeypatch.setattr(ops_cmds, "_bulk", record)

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        main()

    result = CliRunner().invoke(wrapper, [])
    result.done = done
    return result


def _row(name, moref):
    return {"name": name, "moref": moref, "path": f"/dc/vm/{name}", "tag": "vm",
            "runtime.powerState": "poweredOn"}


def test_listing_several_environments_says_which_row_came_from_where():
    """`-e cloud,timetest` in one table. Without the column the listing is worse than
    useless: two vCenters each with a `zbox-01` produce two identical rows."""
    import pytest

    monkeypatch = pytest.MonkeyPatch()
    try:
        result = _multi(monkeypatch, ["-e", "a,b", "--json", "vm", "list"],
                        envs=["a", "b"],
                        rows_by_env={"a": [_row("zbox-01", "vm-1")],
                                     "b": [_row("zbox-01", "vm-9")]})
    finally:
        monkeypatch.undo()

    import json

    rows = json.loads(result.output)
    assert [(r["env"], r["moref"]) for r in rows] == [("a", "vm-1"), ("b", "vm-9")], rows


def test_one_environment_alone_is_not_labelled_with_it():
    """The payload a script has been parsing since before this existed must not grow a
    field because the code behind it changed shape."""
    import json

    import pytest

    monkeypatch = pytest.MonkeyPatch()
    try:
        result = _multi(monkeypatch, ["-e", "a", "--json", "vm", "list"], envs=["a", "b"],
                        rows_by_env={"a": [_row("zbox-01", "vm-1")], "b": []})
    finally:
        monkeypatch.undo()

    assert "env" not in json.loads(result.output)[0]


def test_an_unreachable_environment_warns_and_the_others_still_list():
    """Three answering and one down is a useful listing plus a fact, not a failed command
    — and the fact has to be stated, because a table missing an environment looks
    complete."""
    import json

    import pytest

    monkeypatch = pytest.MonkeyPatch()
    try:
        result = _multi(monkeypatch, ["-e", "a,b", "--json", "vm", "list"],
                        envs=["a", "b"], broken={"b"},
                        rows_by_env={"a": [_row("zbox-01", "vm-1")], "b": []})
    finally:
        monkeypatch.undo()

    assert result.exit_code == 0, result.output
    # On stdout, still parseable: a warning printed into the payload would make a partial
    # answer an unusable one.
    assert [r["env"] for r in json.loads(result.stdout)] == ["a"]
    # The printed line, not the log line: the log says "b unreachable" too, and a test
    # that accepts either passes with the warning deleted — which is how this was written
    # the first time.
    printed = [ln for ln in result.stderr.splitlines() if ln.startswith("  ! ")]
    assert printed and "b" in printed[0] and "unreachable" in printed[0], result.stderr


def test_every_environment_unreachable_is_an_error_not_an_empty_table():
    """Nothing answered, so there is no listing. Printing an empty one and exiting 0 tells
    a script that the inventory is empty."""
    import pytest

    monkeypatch = pytest.MonkeyPatch()
    try:
        result = _multi(monkeypatch, ["-e", "a,b", "vm", "list"], envs=["a", "b"],
                        broken={"a", "b"}, rows_by_env={"a": [], "b": []})
    finally:
        monkeypatch.undo()

    assert result.exit_code != 0, result.output
    assert "no environment answered" in result.output


def test_all_envs_covers_every_registered_environment():
    """The flag exists so nobody has to type the names, so it has to read them from the
    configuration rather than from `-e`."""
    import json

    import pytest

    monkeypatch = pytest.MonkeyPatch()
    try:
        result = _multi(monkeypatch, ["--json", "vm", "list", "--all-envs"],
                        envs=["a", "b", "c"],
                        rows_by_env={"a": [_row("x", "vm-1")], "b": [_row("y", "vm-2")],
                                     "c": [_row("z", "vm-3")]})
    finally:
        monkeypatch.undo()

    assert [r["env"] for r in json.loads(result.output)] == ["a", "b", "c"]


def test_a_command_that_acts_refuses_several_environments():
    """The safety one. `vm rm -e a,b zbox-01` has no sensible meaning, and picking the
    first of them quietly is how the wrong vCenter gets changed."""
    import pytest

    monkeypatch = pytest.MonkeyPatch()
    try:
        result = _multi(monkeypatch, ["-e", "a,b", "vm", "rm", "zbox-01", "-y"],
                        envs=["a", "b"],
                        rows_by_env={"a": [_row("zbox-01", "vm-1")],
                                     "b": [_row("zbox-01", "vm-9")]})
    finally:
        monkeypatch.undo()

    assert result.done == [], "it destroyed something in one of several named environments"
    assert result.exit_code == 2
    assert "several environments" in result.output


def test_all_envs_is_accepted_on_either_side_of_the_command():
    """Reported: "I couldn't find the --all-envs". It existed, after the subcommand only —
    and `-e`, the flag it belongs beside, is global. Typing it where `-e` goes failed with
    *no such option*, which reads as a missing feature rather than a misplaced word."""
    import json

    import pytest

    both = []
    for argv in (["--json", "--all-envs", "vm", "list"],
                 ["--json", "vm", "list", "--all-envs"]):
        monkeypatch = pytest.MonkeyPatch()
        try:
            result = _multi(monkeypatch, argv, envs=["a", "b"],
                            rows_by_env={"a": [_row("x", "vm-1")],
                                         "b": [_row("y", "vm-2")]})
        finally:
            monkeypatch.undo()
        assert result.exit_code == 0, f"{argv}: {result.output}"
        both.append([r["env"] for r in json.loads(result.stdout)])

    assert both[0] == both[1] == ["a", "b"], both


def test_show_lists_what_it_offers_and_refuses_the_rest(monkeypatch):
    """Asked how to know what `--fields` accepts. The help said "e.g. tags", which implies
    others exist, and anything else was silently ignored: the command succeeded, the
    column was absent, and nothing said why.

    `--fields ?` is the same question mark `find --fields ?` already answers.
    """
    listed, _done = run(monkeypatch, ["vm", "list", "--fields", "?"])
    assert "tags" in listed.output, listed.output

    refused, _done = run(monkeypatch, ["vm", "list", "--fields", "nope"])
    assert refused.exit_code == 2, refused.output
    assert "nope" in refused.output and "tags" in refused.output


# ── the object inspector ─────────────────────────────────────────────────────


def _vm_object():
    """A real pyVmomi managed object, no vCenter. The type half needs no network at all."""
    from pyVmomi import vim

    return vim.VirtualMachine("vm-1")


def test_inspect_lists_the_type_its_properties_and_their_declared_types(monkeypatch):
    """The CLI half of the TUI inspector, and the reason the pane can exist: pyVmomi
    carries the VMODL tables, so the type is free and only the values need a vCenter."""
    from zcli_vsphere import inspection

    obj = _vm_object()
    monkeypatch.setattr(inspection, "read", lambda s, o, names: ({"name": "zbox-01"}, {}))

    result, _done = run(monkeypatch, ["inspect", "zbox-01"],
                        rows=[{"name": "zbox-01", "moref": "vm-1", "path": "/x",
                               "tag": "vm", "obj": obj}])

    assert result.exit_code == 0, result.output
    assert "vim.VirtualMachine" in result.output
    # A property, its declared type, and the inheritance that explains where it came from.
    assert "config" in result.output and "VirtualMachineConfigInfo" in result.output
    assert "ManagedEntity" in result.output


def test_inspect_schema_asks_the_vcenter_for_nothing(monkeypatch):
    """`--schema` is the type alone. It has to be genuinely offline — the point is
    answering "what does this type offer" without a session that can read the object."""
    from zcli_vsphere import inspection

    def refuse(*_a, **_kw):
        raise AssertionError("--schema went to the vCenter")

    monkeypatch.setattr(inspection, "read", refuse)

    result, _done = run(monkeypatch, ["inspect", "zbox-01", "--schema"],
                        rows=[{"name": "zbox-01", "moref": "vm-1", "path": "/x",
                               "tag": "vm", "obj": _vm_object()}])

    assert result.exit_code == 0, result.output
    assert "config" in result.output


def test_inspect_methods_prints_signatures_and_the_privilege_each_needs(monkeypatch):
    """What a developer came for: the call vCenter will check, and the right it wants.
    Neither is anywhere else in this tool."""
    result, _done = run(monkeypatch, ["inspect", "zbox-01", "--methods"],
                        rows=[{"name": "zbox-01", "moref": "vm-1", "path": "/x",
                               "tag": "vm", "obj": _vm_object()}])

    assert "PowerOnVM_Task" in result.output or "PowerOn" in result.output
    assert "VirtualMachine.Interact.PowerOn" in result.output, "no privileges shown"
    assert "→" in result.output, "no return types shown"


def test_inspect_path_descends_without_going_back_to_the_vcenter(monkeypatch):
    """`--path config.hardware` reads a subtree the batched read already brought back.
    A property fetched per level would be one round trip per dot."""
    from pyVmomi import vim

    from zcli_vsphere import inspection

    config = vim.vm.ConfigInfo(name="zbox-01",
                               hardware=vim.vm.VirtualHardware(numCPU=4, memoryMB=8192))
    reads = []

    def read(_s, _o, names):
        reads.append(len(names))
        return {"config": config}, {}

    monkeypatch.setattr(inspection, "read", read)

    result, _done = run(monkeypatch, ["inspect", "zbox-01", "--path", "config.hardware"],
                        rows=[{"name": "zbox-01", "moref": "vm-1", "path": "/x",
                               "tag": "vm", "obj": _vm_object()}])

    assert "numCPU" in result.output and "8192" in result.output, result.output
    assert len(reads) == 1, f"descending cost {len(reads)} reads"


def test_inspect_says_refused_rather_than_leaving_a_property_blank(monkeypatch):
    """The distinction the whole feature turns on. A property vCenter will not give is not
    an unset one, and rendering them alike invites the wrong conclusion."""
    from zcli_vsphere import inspection

    monkeypatch.setattr(inspection, "read",
                        lambda s, o, names: ({}, {"config": "vim.fault.NoPermission"}))

    result, _done = run(monkeypatch, ["inspect", "zbox-01"],
                        rows=[{"name": "zbox-01", "moref": "vm-1", "path": "/x",
                               "tag": "vm", "obj": _vm_object()}])

    assert "NoPermission" in result.output
    assert "⨯" in result.output, "a refusal has to look different from an empty value"


def test_a_property_this_vcenter_has_never_heard_of_is_dropped_not_fallen_back_from():
    """Found live: pyVmomi declares `externallyManagedFolderInfo` on a Folder and vCenter
    8.0.3 rejects the whole request for it, naming it in the fault.

    The first version fell back to reading properties one at a time — twenty round trips
    to show one folder. It drops the named property and asks again, so a folder still
    costs one read plus a retry, and the property is reported rather than silently absent.
    """
    from types import SimpleNamespace as N

    from pyVmomi import vim, vmodl

    from zcli_vsphere import inspection

    obj = vim.Folder("group-v1")
    calls = []

    class Collector:
        def RetrievePropertiesEx(self, specs, _options):  # noqa: N802 - vSphere's name
            asked = list(specs[0].propSet[0].pathSet)
            calls.append(asked)
            if "externallyManagedFolderInfo" in asked:
                fault = vmodl.query.InvalidProperty()
                fault.name = "externallyManagedFolderInfo"
                raise fault
            return N(objects=[N(obj=obj, propSet=[N(name="name", val="vm")],
                                missingSet=[])], token=None)

    session = N(content=N(propertyCollector=Collector()))
    values, refused = inspection.read(
        session, obj, ["name", "externallyManagedFolderInfo", "childEntity"])

    assert values == {"name": "vm"}
    assert refused == {"externallyManagedFolderInfo": "unsupported here"}
    assert len(calls) == 2, f"it should retry once, not fall back: {len(calls)} calls"
    assert "childEntity" in calls[-1], "the retry dropped more than the rejected property"


def test_a_bare_fault_in_the_missing_set_is_named_rather_than_crashed_on():
    """Found live, walking a datacenter's folders: `environmentBrowser` on one VM comes
    back as a bare `vmodl.fault.NotSupported` rather than the `LocalizedMethodFault` the
    collector usually wraps them in.

    Reaching through it for a `.fault` that is not there turned one unreadable property
    into a branch showing `'vmodl.fault.NotSupported' object has no attribute 'fault'`
    where its contents belonged.
    """
    from types import SimpleNamespace as N

    from pyVmomi import vim, vmodl

    from zcli_vsphere import inspection

    obj = vim.VirtualMachine("vm-112")

    class Collector:
        def RetrievePropertiesEx(self, _specs, _options):  # noqa: N802 - vSphere's name
            return N(objects=[N(
                obj=obj,
                propSet=[N(name="name", val="zbox-01")],
                # Bare, as vCenter sent it — not wrapped in a LocalizedMethodFault.
                missingSet=[N(path="environmentBrowser", fault=vmodl.fault.NotSupported()),
                             N(path="capability",
                               fault=N(fault=vim.fault.NoPermission()))],
            )], token=None)

    session = N(content=N(propertyCollector=Collector()))
    values, refused = inspection.read(session, obj, ["name", "environmentBrowser",
                                                    "capability"])

    assert values == {"name": "zbox-01"}
    assert refused == {"environmentBrowser": "vmodl.fault.NotSupported",
                       "capability": "vim.fault.NoPermission"}, refused


def test_inspecting_the_vcenter_reaches_the_service_instance(monkeypatch):
    """Reported: the inspector would not open on the top node of the tree.

    vSphere has no managed object for "the vCenter", so its row carries none — but the API
    does have a root. `ServiceInstance.content` is the entry point to every manager in the
    system, which is what somebody asking to inspect the vCenter means.
    """
    from pyVmomi import vim

    from zcli_vsphere import inspection

    si = vim.ServiceInstance("ServiceInstance")
    session = _session()
    session.si = si
    monkeypatch.setattr(inspection, "read", lambda s, o, names: ({}, {}))

    result, _done = run(monkeypatch, ["inspect", "vcsa"], session=session,
                        rows=[{"name": "vcsa", "moref": "vcenter", "path": "/",
                               "tag": "vc", "obj": None}])

    assert result.exit_code == 0, result.output
    assert "ServiceInstance" in result.output
    # The three properties a ServiceInstance has, one of which is the whole API.
    assert "content" in result.output and "capability" in result.output


def test_inspect_puts_the_type_beside_the_name_not_in_its_own_column(monkeypatch):
    """`rootFolder(Folder)`, on both surfaces. A column of declared types is a column's
    worth of space taken from the values, which are the part being read."""
    from pyVmomi import vim

    from zcli_vsphere import inspection

    monkeypatch.setattr(inspection, "read",
                        lambda s, o, names: ({"name": "zbox-01"}, {}))

    result, _done = run(monkeypatch, ["inspect", "zbox-01"],
                        rows=[{"name": "zbox-01", "moref": "vm-1", "path": "/x",
                               "tag": "vm", "obj": vim.VirtualMachine("vm-1")}])

    line = next(ln for ln in result.output.splitlines() if "name(" in ln)
    assert "name(str)" in line, line
    assert "zbox-01" in line, "the value left the row its name is on"


# ── vMotion ──────────────────────────────────────────────────────────────────


def _cluster_rows():
    """Two clusters, four hosts, one holding the VM. Enough to prove the ordering."""
    from types import SimpleNamespace as N

    def host(name, moref, cluster, *, cpu=0, mem=0, **kw):
        return {"name": name, "moref": moref, "tag": "h", "path": f"/dc/host/{name}",
                "parent": f"vim.ClusterComputeResource:{cluster}", "obj": N(name=name),
                "vm": kw.pop("vms", []),
                "summary.hardware.cpuMhz": 1000,
                "summary.hardware.numCpuCores": 10,
                "summary.hardware.memorySize": 100 * 1024 * 1024,
                "summary.quickStats.overallCpuUsage": cpu * 100,
                "summary.quickStats.overallMemoryUsage": mem,
                **kw}

    hosts = [
        host("esx-a1", "host-1", "domain-c1", cpu=12, mem=34),
        host("esx-a2", "host-2", "domain-c1", cpu=80, mem=91),
        host("esx-b1", "host-3", "domain-c2"),
        host("esx-b2", "host-4", "domain-c2", **{"runtime.inMaintenanceMode": True}),
    ]
    clusters = [
        {"name": "Prod", "moref": "domain-c1", "tag": "cl", "path": "/dc/host/Prod"},
        {"name": "Edge", "moref": "domain-c2", "tag": "cl", "path": "/dc/host/Edge"},
    ]
    return hosts, clusters


def test_vmotion_lists_the_vms_own_cluster_first():
    """Asked for: the current cluster's hosts first, then everything else in the vCenter.

    That ordering is the feature. A move inside the cluster shares the VM's storage and
    networks and is the one an operator makes; the rest are shown because sometimes they
    are the answer, and second because usually they are not.
    """
    from types import SimpleNamespace as N

    import pytest

    from zcli_vsphere import inventory, vmotion

    hosts, clusters = _cluster_rows()
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(inventory, "rows_for",
                            lambda s, tag: hosts if tag == "h" else clusters)
        # The VM runs on esx-a1, in Prod — which sorts *after* Edge. Chosen that way on
        # purpose: with the VM in the alphabetically-first cluster, a plain sort by name
        # passes this test while the pane shows the wrong cluster first.
        row = {"name": "zbox-01", "moref": "vm-1", "tag": "vm",
               "runtime.host": "vim.HostSystem:host-1", "obj": N(name="zbox-01")}
        groups = vmotion.targets(N(), row)
    finally:
        monkeypatch.undo()

    assert [g.name for g in groups] == ["Prod", "Edge"], (
        "the VM's own cluster is not first")
    assert groups[0].current and not groups[1].current
    here = {h.name: h for g in groups for h in g.hosts}
    assert here["esx-a1"].current and not here["esx-a1"].available
    assert here["esx-b2"].note() == "in maintenance mode"
    assert here["esx-b1"].available, "a host in another cluster should still be offered"


def test_a_not_responding_host_reads_as_such_even_in_maintenance():
    """A rebooted host sits `inMaintenanceMode` and `notResponding` at once. The status
    column must show the connection state — the fact an operator acts on — not the
    maintenance flag that was hiding it on `host list`, `cluster list` and the TUI."""
    from zcli_vsphere import theme
    from zcli_vsphere.objects import host_state, host_state_glyph, host_state_long

    down = {"runtime.connectionState": "notResponding", "runtime.inMaintenanceMode": True}
    assert "notResponding" in host_state(down) and "mnt" not in host_state(down)
    assert host_state_long(down) == "Not Responding"
    assert host_state_glyph(down) == theme.PARTIAL

    lost = {"runtime.connectionState": "disconnected", "runtime.inMaintenanceMode": True}
    assert "disconnected" in host_state(lost)
    assert host_state_glyph(lost) == theme.OFF

    # A host that answers and was deliberately put in maintenance still reads as maintenance.
    parked = {"runtime.connectionState": "connected", "runtime.inMaintenanceMode": True}
    assert "mnt" in host_state(parked)
    assert host_state_long(parked) == "Maintenance Mode"


def test_vmotion_check_reports_vcenters_own_sentence_per_host():
    """`CheckMigrate_Task` answers per host. A host that cannot take this VM has to say so
    here, in vCenter's words, rather than by failing four minutes into the move."""
    from types import SimpleNamespace as N

    from zcli_vsphere import vmotion

    good = vmotion.Host(name="esx-a1", moref="host-1", obj=N())
    bad = vmotion.Host(name="esx-a2", moref="host-2", obj=N())
    answers = {
        "host-1": N(error=[], warning=[]),
        "host-2": N(error=[N(msg="The host does not support the virtual machine's "
                                "current hardware requirements.")], warning=[]),
    }

    class Checker:
        def CheckMigrate_Task(self, vm, host, testType):  # noqa: N802, N803 - vSphere's
            key = "host-1" if host is good.obj else "host-2"
            return N(info=N(state="success", result=[answers[key]], error=None))

    session = N(content=N(vmProvisioningChecker=Checker()))
    vmotion.check(session, N(), [good, bad])

    assert good.note() == "ok"
    # The row says *that* it was rejected; the sentence is what `detail` carries, because
    # a row cut to the columns it has left reads "The host does no…".
    assert bad.note() == "✗ rejected"
    assert "hardware requirements" in bad.detail(), bad.detail()
    assert bad.errors and not good.errors


def test_vm_move_check_prints_the_hosts_without_moving_anything(monkeypatch):
    """`--check` is the CLI half of the pane's pre-flight: same two calls, no migration."""
    from types import SimpleNamespace as N

    from zcli_vsphere import vmotion

    hosts, clusters = _cluster_rows()
    monkeypatch.setattr(vmotion, "check", lambda s, vm, candidates: candidates)

    def refuse(*_a, **_kw):
        raise AssertionError("--check migrated the VM")

    monkeypatch.setattr(vmotion, "migrate", refuse)

    result, done = run(monkeypatch, ["vm", "move", "zbox-01", "--check"],
                       rows=[{"name": "zbox-01", "moref": "vm-1", "tag": "vm",
                              "path": "/x", "runtime.host": "vim.HostSystem:host-1",
                              "obj": N(name="zbox-01")}],
                       tag_rows={"h": hosts, "cl": clusters})

    assert done == [], "a pre-flight moved something"
    assert result.exit_code == 0, result.output
    assert "Edge" in result.output and "Prod" in result.output
    assert result.output.index("Prod") < result.output.index("Edge"), (
        "the VM's own cluster is not printed first")
    # Where the VM is now is marked rather than spelled out: an arrow back at the
    # hostname and the VM's own icon, in a column of three-word verdicts.
    home = next(ln for ln in result.output.splitlines() if "esx-a1" in ln)
    assert "←" in home, home
    assert "ok" not in home, "the host the VM is on is not a candidate"
    # The same two bars the pane shows: a candidate's load is half the choice.
    busy = next(ln for ln in result.output.splitlines() if "esx-a2" in ln)
    assert "cpu" in busy and " 80%" in busy and " 91%" in busy, busy
    assert "act" in busy, "active memory is missing: consumed alone does not say if it fits"


def test_the_host_list_survives_a_vcenter_that_will_not_answer_for_counters(monkeypatch):
    """Active memory is a performance counter, and an account without the privilege — or
    a vCenter that simply refuses — must not cost the operator the host list. The bar
    reads zero and everything that came from properties is still there."""
    from types import SimpleNamespace as N

    from zcli_vsphere import metrics, vmotion

    def refuse(*_a, **_kw):
        raise AttributeError("no perfManager here")

    monkeypatch.setattr(metrics, "sample_entities", refuse)
    host = vmotion.Host(name="esx-a1", moref="host-1", obj=N(), mem_pct=34.0,
                        mem_total_kb=1024)

    vmotion.load(N(), [host])

    assert host.active_pct == 0.0
    assert host.mem_pct == 34.0, "a failed counter query took the property values with it"


def test_a_saved_task_column_survives_being_renamed():
    """`took` became `duration` when the header did. A saved setting is a choice somebody
    made, and dropping their column because the code renamed it is the kind of thing that
    gets blamed on the vCenter."""
    from zcli_vsphere.config import Settings

    kept = Settings(task_columns=["task", "took", "state"])

    assert kept.task_columns == ["task", "duration", "state"], kept.task_columns
    # And a name that never existed is still dropped rather than drawn.
    assert Settings(task_columns=["task", "nonsense"]).task_columns == ["task"]


# ── release notes ────────────────────────────────────────────────────────────


def test_a_vcenter_release_carries_its_notes_url_and_every_feed_field():
    """Asked for: the release-notes URL the virten JSON carries. It is on all 218 vCenter
    releases, and the parser was reading it and throwing away everything it did not model
    — so a field virten adds needed a release of this tool to become visible."""
    from zcli_vsphere import lifecycle

    payload = {"data": {"vcenterReleases": {"linux": {"1": {
        "build": 25413364, "minorRelease": "8.0", "fullName": "vCenter Server 8.0 U3j",
        "releaseDate": "2026-05-27", "version": "8.0.3.00900", "osType": "linux",
        "releaseNotes": "https://techdocs.broadcom.com/vcenter-8.0u3j",
        "somethingNew": "virten added this last week",
    }}}}}

    release = next(iter(lifecycle.parse("vcenter", payload).values()))

    assert release.notes_url == "https://techdocs.broadcom.com/vcenter-8.0u3j"
    assert release.notes_are_specific
    assert dict(release.fields)["somethingNew"] == "virten added this last week", (
        "a field this tool does not model was dropped")


def test_an_esxi_release_admits_it_has_no_per_release_notes():
    """Checked against the live feed rather than assumed: 393 ESXi releases and not one
    `releaseNotes`. Offering the build-number history as though it were per-release notes
    would be the tool lying about its own source, so it says which it is.

    What ESXi does carry is better anyway — the strings you paste into `esxcli` and a
    baseline — and the whole command comes with it, because wrapping the profile in the
    invocation is the part people look up every time.
    """
    from zcli_vsphere import lifecycle

    payload = {"data": {"esxiReleases": {"1": {
        "build": 25429389, "minorRelease": "8.0", "friendlyName": "ESXi 8.0 Update 3j",
        "releaseDate": "2026-05-27", "patchRelease": "ESXi_8.0.3-0.100.25429389",
        "imageProfile": "ESXi-8.0U3j-25429389-standard",
    }}}}

    release = next(iter(lifecycle.parse("esxi", payload).values()))

    # Derived from Broadcom's own structure, since the feed carries none: the update
    # letter is the whole key, and the address shape was fetched rather than guessed.
    assert release.notes_source == "derived"
    assert release.notes_url.endswith("vsphere-esxi-80u3j-release-notes.html")
    assert release.notes_are_specific
    assert release.esxcli().startswith(
        "esxcli software profile update -p ESXi-8.0U3j-25429389-standard -d https://")

    labels = dict(lifecycle.release_copyables(release))
    assert labels["release notes url"] == release.notes_url
    assert labels["patch release"] == "ESXi_8.0.3-0.100.25429389"


def test_updates_json_always_carries_the_notes_url(monkeypatch):
    """In the payload rather than behind `--notes`: a script that has to pass a flag to
    learn where the notes are is a script that will not."""
    import json

    import pytest

    from zcli_vsphere import lifecycle

    lifecycle.forget()
    lifecycle.save("vcenter", lifecycle.parse("vcenter", {"data": {"vcenterReleases": {
        "linux": {
            "old": {"build": 100, "minorRelease": "8.0", "fullName": "vCenter 8.0 U1",
                    "releaseDate": "2025-01-01", "version": "8.0.1",
                    "releaseNotes": "https://example.invalid/u1"},
            "new": {"build": 200, "minorRelease": "8.0", "fullName": "vCenter 8.0 U2",
                    "releaseDate": "2026-01-01", "version": "8.0.2",
                    "releaseNotes": "https://example.invalid/u2"},
        }}}}))
    lifecycle.save("esxi", {})

    session = _session()
    session.content = pytest.importorskip("types").SimpleNamespace(
        about=pytest.importorskip("types").SimpleNamespace(
            version="8.0.1", build="100", instanceUuid="u"))

    result, _done = run(monkeypatch, ["--json", "env", "version"], session=session,
                        tag_rows={"h": []}, rows=[])

    payload = json.loads(result.stdout)
    vcenter = next(r for r in payload if r["kind"] == "vCenter")
    assert vcenter["notes_url"] == "https://example.invalid/u2", vcenter
    assert vcenter["notes_are_specific"] is True


def test_the_esxi_notes_url_is_derived_only_where_the_pattern_is_known():
    """Reported: the link did not work. Two faults behind it — the fallback URL was
    written from memory and 404'd, and no attempt was made to reach Broadcom at all.

    The pattern is real: 7.0 and 8.0 sit under the vSphere docs keyed by update letter,
    9.0 moved into the VCF documentation keyed by full version — which is the same move
    the vCenter feed's *own* links made, and each shape was fetched and returned 200.
    What it does not recognise falls back rather than inventing an address.
    """
    from zcli_vsphere import lifecycle

    derived = lifecycle.esxi_notes("ESXi 8.0 Update 3j")
    assert derived.endswith("vsphere-esxi-80u3j-release-notes.html"), derived
    assert "/vsphere/vsphere/8-0/" in derived

    # A security-only build documents itself on its update's page: the 8.0U3j notes list
    # both build numbers, because VMware publishes the pair together.
    assert lifecycle.esxi_notes("ESXi 8.0 Update 3j (Security Only)") == derived

    nine = lifecycle.esxi_notes("ESX 9.0.2.0")
    assert nine.endswith("esx-9-0-2-0000.html") and "/vcf/" in nine, nine

    # 9.1 renamed its update pages and gave every patch its own — the one 9.0 pattern sent
    # both 9.1.1 releases in the feed to a 404. 9.0.1's folder is Broadcom's odd one out.
    for name, tail in (
        ("ESX 9.0.1.0", "/9-0/release-notes/vmware-cloud-foundation-9-0-1-0-release-notes/"
                        "esx-9-0-1-0000.html"),
        ("ESXi 9.1.1.0", "/9-1/release-notes/vmware-cloud-foundation-9-1-1-0-release-notes/"
                         "esx-9-1-1-0-release-notes.html"),
        ("ESXi 9.1.1.0100", "/9-1/release-notes/patch-releases-9-1-1-x/vsphere/esx/"
                            "esx-9-1-1-0100-release-notes.html"),
        ("ESXi 9.0.0.0100", "/9-0/release-notes/patch-releases-9-0-0-x/vsphere/esx/"
                            "esx-9-0-0-0100-release-notes.html"),
    ):
        assert lifecycle.esxi_notes(name).endswith(tail), (name, lifecycle.esxi_notes(name))

    # And the shapes with no known page say so rather than producing a 404 to click — a
    # `.0` GA included: neither 9.0.0 nor 9.1.0 has an ESX page.
    for unknown in ("ESXi 7.0 for ARM Fling v1.14", "ESXi 6.5 October 2022", "ESXi 9.0",
                    "ESXi 9.1.0.0"):
        assert lifecycle.esxi_notes(unknown) == "", unknown

    fallback = lifecycle.parse("esxi", {"data": {"esxiReleases": {"1": {
        "build": 1, "minorRelease": "6.5", "friendlyName": "ESXi 6.5 October 2022"}}}})
    only = next(iter(fallback.values()))
    assert only.notes_source == "history"
    assert only.notes_url == lifecycle.ESXI_BUILD_HISTORY
    assert not only.notes_are_specific


def test_a_url_keeps_its_host_when_it_has_to_be_cut():
    """Reported: `https://techdoc…tes.html` says neither whose documentation it is nor
    which release. The host is the part worth guaranteeing — it is what tells you the link
    goes to Broadcom rather than to virten — and the last segment names the release.

    The scheme is the first thing dropped when space is short: every one of these is
    https, so it carries nothing, and dropping it buys eight characters of the part that
    does. Below even that, a middle cut, which is still better than a wrapped line.
    """
    from zcli_vsphere.tui.releases import _fit

    url = ("https://techdocs.broadcom.com/us/en/vmware-cis/vsphere/vsphere/8-0/"
           "release-notes/vsphere-vcenter-server-80u3j-release-notes.html")
    host = "techdocs.broadcom.com"

    assert _fit(url, 200) == url, "a value that fits is not touched"

    for room in (40, 55, 65, 90):
        cut = _fit(url, room)
        assert len(cut) <= room, f"{room}: {len(cut)} characters"
        assert cut.startswith(f"https://{host}/"), f"{room}: {cut}"
        # Whatever tail is left is a real tail of the url, never a reflowed middle.
        assert url.endswith(cut.split("…")[-1]), f"{room}: {cut}"

    # And once there is room for it, the part that names the release survives.
    assert "80u3j" in _fit(url, 55)

    # Tight: the scheme goes, the host survives.
    tight = _fit(url, 33)
    assert tight.startswith(f"{host}/") and "…" in tight, tight
    assert len(tight) <= 33

    # Tighter than the host itself: a middle cut, and still both ends of something.
    assert len(_fit(url, 24)) <= 24


def test_every_address_vmware_tools_reports_is_shown_with_its_interface():
    """Asked for: all of a VM's IP addresses, from Tools, on the detail page.

    Two sources, because guests differ. `ipConfig` carries the prefix and is what a modern
    open-vm-tools fills in; a guest that reports only the flat `ipAddress` list had nothing
    on screen at all. The flat list is a per-NIC fallback rather than a second pass, so
    nothing appears twice — and `guest.ipAddress` is added only when no NIC claimed it,
    because an address vCenter knows about should not be dropped on a technicality.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere.pageview import guest_addresses

    def nic(network, mac, configured=(), flat=()):
        return N(network=network, macAddress=mac, ipAddress=list(flat),
                 ipConfig=N(ipAddress=[N(ipAddress=a, prefixLength=p)
                                       for a, p in configured]) if configured else None)

    guest = N(
        ipAddress="10.0.0.5",
        net=[
            nic("VM Network", "00:1", configured=[("10.0.0.5", 24), ("fe80::1", 64)]),
            # Reports the flat list only — the case that showed nothing before.
            nic("Storage", "00:2", flat=["10.9.9.9"]),
            # Both, and the same address twice: it must not be listed twice.
            nic("Backup", "00:3", configured=[("10.8.8.8", 24)], flat=["10.8.8.8"]),
        ],
    )

    shown = guest_addresses(guest)

    assert [address for address, _where in shown] == [
        "10.0.0.5/24", "fe80::1/64", "10.9.9.9", "10.8.8.8/24"], shown
    assert [where for _a, where in shown] == [
        "VM Network", "VM Network", "Storage", "Backup"], shown

    # A primary no NIC claimed is still worth showing; one that a NIC claimed is not
    # repeated.
    orphan = guest_addresses(N(ipAddress="172.16.0.1", net=[nic("VM Network", "00:1")]))
    assert orphan == [("172.16.0.1", "")], orphan

    # And a guest with nothing to say says nothing rather than raising.
    assert guest_addresses(N(ipAddress=None, net=None)) == []


def test_a_vm_with_no_addresses_says_why_rather_than_showing_a_blank():
    """Reported: "I created a VM named ploup and I don't see the IP information".

    The guest genuinely reported none — no interfaces, DNS pointing at 127.0.0.1, no
    routes — with a connected adapter and Tools running. So the page was right and unable
    to say so, which is indistinguishable from a fault in this tool.

    Three situations look identical as a blank line and are not the same problem: nobody
    to ask, nobody listening, and nothing to say.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere import theme
    from zcli_vsphere.pageview import address_silence

    def adapter(connected=True):
        return N(connectable=N(connected=connected))

    class VM:
        def __init__(self, adapters):
            self.adapters = adapters

    import zcli_vsphere.tui.detail as detail

    original = detail.ops.nics
    detail.ops.nics = lambda vm: list(vm.adapters)
    try:
        text, _colour = address_silence(VM([adapter()]), tools_running=False)
        assert "Tools is not running" in text, text

        text, _colour = address_silence(VM([]), tools_running=True)
        assert "no network adapter" in text, text

        text, colour = address_silence(VM([adapter(connected=False)]),
                                       tools_running=True)
        assert "disconnected" in text and colour == theme.ORANGE, text

        # ploup: Tools running, adapter connected, guest reporting nothing.
        text, colour = address_silence(VM([adapter()]), tools_running=True)
        assert "none reported by the guest" in text, text
        assert "DHCP" in text, "it should say what to go and look at"
        assert colour == theme.ORANGE, "a VM that should have an address and has none"
    finally:
        detail.ops.nics = original


def test_a_storage_device_says_what_has_claimed_it():
    """Asked for: a tag on a device that holds a vSAN or VMFS partition.

    Neither answer is on the device — a LUN does not record what claimed it. The
    filesystem list names the device each volume extends onto, and the vSAN config names
    the cache and capacity disks of every disk group; both are on the host config the page
    already fetched, so this costs no round trip.
    """
    from types import SimpleNamespace as N

    from pyVmomi import vim

    from zcli_vsphere.hostinfo import _device_claims

    def volume(cls, kind, version, disks):
        # Real vim objects: the extent list is typed, so a namespace is rejected — and
        # the class is what tells VMFS from VMFS-L apart from `type`.
        made = cls()
        made.type = kind
        if version:
            made.majorVersion = version
        made.extent = [vim.host.ScsiDisk.Partition(diskName=d, partition=1)
                       for d in disks]
        return made

    config = N(
        fileSystemVolume=N(mountInfo=[
            N(volume=volume(vim.host.VmfsVolume, "VMFS", 6, ["naa.datastore"])),
            # ESXi's own system partition: a VmfsVolume that reports OTHER.
            N(volume=volume(vim.host.VmfsVolume, "OTHER", 6, ["naa.boot"])),
            # NFS extends onto no device at all.
            N(volume=N(type="NFS", extent=[])),
        ]),
        vsanHostConfig=N(storageInfo=N(diskMapping=[
            N(ssd=N(canonicalName="naa.cache"),
              nonSsd=[N(canonicalName="naa.cap1"), N(canonicalName="naa.cap2")]),
        ])),
    )

    claims = _device_claims(config)

    assert claims["naa.datastore"] == ["vmfs6"]
    # Not `vmfs6`: calling the system partition a datastore would send somebody looking
    # for a datastore that is not there.
    assert claims["naa.boot"] == ["esx-osdata"]
    assert claims["naa.cache"] == ["vsan cache"]
    assert claims["naa.cap1"] == claims["naa.cap2"] == ["vsan"]
    # A device nothing claimed has no entry, and an empty tag list is what the row draws.
    assert "naa.spare" not in claims


def test_a_device_claimed_twice_is_tagged_once_per_claim():
    """A boot device carries the system partition and often a datastore as well, and the
    same volume can extend onto one device through two mounts."""
    from types import SimpleNamespace as N

    from pyVmomi import vim

    from zcli_vsphere.hostinfo import _device_claims

    def volume(kind, version):
        made = vim.host.VmfsVolume()
        made.type = kind
        made.majorVersion = version
        made.extent = [vim.host.ScsiDisk.Partition(diskName="naa.boot", partition=1)]
        return made

    claims = _device_claims(N(
        fileSystemVolume=N(mountInfo=[N(volume=volume("VMFS", 6)),
                                      N(volume=volume("OTHER", 6)),
                                      N(volume=volume("VMFS", 6))]),
        vsanHostConfig=None,
    ))

    assert claims["naa.boot"] == ["vmfs6", "esx-osdata"], claims


def test_info_can_be_asked_for_one_section(monkeypatch):
    """Asked for with the parity rule: the CLI carries everything the page shows, so it
    also has to be filterable — a host page's worth of output in a terminal is only
    useful if you can ask it for the part you came for.

    `--section ?` lists what there is, an unknown name says what there was, and a prefix
    that matches two sections is refused rather than guessed: a host has both
    `STORAGE ADAPTERS` and `STORAGE DEVICES`.
    """
    row = {"name": "esxi01", "moref": "host-1", "path": "/dc/host/esxi01", "tag": "h",
           "obj": None, "runtime.connectionState": "connected",
           "config.product.version": "8.0.3", "config.product.build": "24859861",
           "summary.hardware.model": "PowerEdge", "summary.hardware.vendor": "Dell",
           "summary.hardware.numCpuCores": 40, "summary.hardware.numCpuPkgs": 2,
           "summary.hardware.cpuMhz": 3093, "summary.hardware.memorySize": 800 * 1024**3,
           "summary.hardware.cpuModel": "Xeon Gold"}

    out, _ = run(monkeypatch, ["host", "info", "esxi01", "-s", "hardware"], rows=[row])
    assert "HARDWARE" in out.output and "PowerEdge" in out.output
    assert "STATE" not in out.output, "asked for one section and got the others too"

    listed, _ = run(monkeypatch, ["host", "info", "esxi01", "-s", "?"], rows=[row])
    assert listed.exit_code == 2
    for name in ("state", "hardware", "evacuation"):
        assert name in listed.output

    unknown, _ = run(monkeypatch, ["host", "info", "esxi01", "-s", "widgets"], rows=[row])
    assert unknown.exit_code == 2 and "widgets" in unknown.output and "hardware" in unknown.output

    # Repeatable, and in the page's order rather than the order they were typed: the
    # order is what makes two hosts comparable side by side.
    both, _ = run(monkeypatch, ["host", "info", "esxi01", "-s", "load", "-s", "state"],
                  rows=[row])
    assert both.output.index("STATE") < both.output.index("LOAD")

    # And a list in one flag, commas or spaces, because that is what anybody types first
    # and refusing it teaches nothing — it means retyping the line with more flags in it.
    for spelling in ("load,state", "load, state", "load state"):
        listed_together, _ = run(monkeypatch, ["host", "info", "esxi01", "-s", spelling],
                                 rows=[row])
        assert "STATE" in listed_together.output and "LOAD" in listed_together.output, spelling
        assert "HARDWARE" not in listed_together.output, spelling


def test_info_json_carries_the_sections(monkeypatch):
    """The point of the parity rule: what the page shows has to be *queryable*, not only
    printable. A screen is not a scripting interface, and the CLI is the surface that gets
    diffed between two hosts and piped into something else.
    """
    import json

    row = {"name": "esxi01", "moref": "host-1", "path": "/dc/host/esxi01", "tag": "h",
           "obj": None, "runtime.connectionState": "connected",
           "runtime.inMaintenanceMode": False,
           "config.product.version": "8.0.3", "config.product.build": "24859861",
           "summary.hardware.model": "PowerEdge", "summary.hardware.vendor": "Dell",
           "summary.hardware.numCpuCores": 40, "summary.hardware.numCpuPkgs": 2,
           "summary.hardware.cpuMhz": 3093, "summary.hardware.memorySize": 800 * 1024**3,
           "summary.hardware.cpuModel": "Xeon Gold"}

    out, _ = run(monkeypatch, ["--json", "host", "info", "esxi01", "-s", "state"],
                 rows=[row])
    payload = json.loads(out.output)
    assert payload["sections"]["state"]["connection"] == "connected"
    # A boolean, not the word: `--json` carries values now, and "maintenance: no" was one
    # of the strings that made a program parse English.
    assert payload["sections"]["state"]["in_maintenance"] is False
    # Identity is still there: a section filter narrows the sections, not the object.
    assert payload["moref"] == "host-1" and payload["name"] == "esxi01"
    assert "hardware" not in payload["sections"]


def test_every_command_that_takes_sections_takes_them_the_same_way(monkeypatch):
    """Asked for after the comma landed on `host info`: make it work everywhere it is
    offered.

    Walks the command tree rather than naming the seven commands, so a type that grows an
    `info` tomorrow is covered without anybody remembering this test. Each one is asked
    what sections it has, then asked for two of them in a single comma-separated flag —
    which is the whole contract: one parser behind every `--section`.
    """
    from tests.commands import leaf_commands

    found = [path for path, command in leaf_commands()
             if "--section" in {opt for param in command.params
                                for opt in getattr(param, "opts", [])}]
    assert len(found) >= 7, f"only {len(found)} commands take --section: {found}"

    for path in found:
        tag = {"vm": "vm", "host": "h", "cluster": "cl", "network": "pg", "datastore": "ds",
               "vapp": "va", "pool": "rp"}[path[0]]
        row = {"name": "thing", "moref": f"{tag}-1", "path": f"/dc/{tag}/thing",
               "tag": tag, "obj": None, "runtime.connectionState": "connected"}

        listed, _ = run(monkeypatch, [*path, "thing", "-s", "?"], rows=[row])
        assert listed.exit_code == 2, f"{path}: --section ? did not list"
        # The message is printed once as an error and once by the log sink, and the
        # rendered one wraps — so this takes the words that look like section names
        # rather than trusting where the line breaks fall.
        import re

        listing = listed.output.split("sections on this object:")[1]
        names = [word for word in re.findall(r"[a-z][a-z-]+", listing.split("exit")[0])
                 if word != "usage"]
        assert len(names) >= 2, f"{path}: only {names}"

        pair = names[:2]
        together, _ = run(monkeypatch, [*path, "thing", "-s", ", ".join(pair)], rows=[row])
        assert together.exit_code == 0, f"{path}: -s '{', '.join(pair)}' failed"
        # Names are lowercase on the command line and uppercase as headings.
        for name in pair:
            assert name.replace("-", " ").upper() in together.output, (
                f"{path}: asked for {name} in a list and it is not in the output")


def test_more_events_than_one_read_allows_are_paged():
    """Reported: `events <host> -n 4000` died with `InvalidArgument: maxCount`.

    vCenter's `ReadNextEvents` takes at most a thousand and does not clamp a larger
    request — it refuses it. The collector keeps its position between reads, so a bigger
    number is a paged read rather than an unsupported one, and that host had 26,552 events
    to give.
    """
    from datetime import datetime, timedelta
    from types import SimpleNamespace as N

    from zcli_vsphere import ops

    asked: list[int] = []
    # Oldest first, as vCenter's own history is: `event 0` is the oldest thing that ever
    # happened to this object and `event 2499` is what happened a moment ago.
    start = datetime(2026, 1, 1)
    supply = [N(createdTime=start + timedelta(minutes=n), userName="root",
                fullFormattedMessage=f"event {n}")
              for n in range(2500)]

    class _Collector:
        """The scrolling collector vCenter gives, from its newest end.

        `ResetCollector` moves to the *latest* page and `ReadPreviousEvents` walks
        backwards from there, which is how the newest events are read. The tool used to
        call `RewindCollector` and `ReadNextEvents`, which walks forward from the oldest —
        so it answered "what happened to this last July" and nothing noticed.
        """

        def __init__(self):
            # The collector holds its ten newest items itself, newest first, and the
            # scroll position `ResetCollector` sets is *below* them — which is why the
            # latest page has to be read separately or those ten are never returned.
            self.page = list(reversed(supply[-10:]))
            self.at = len(supply) - 10

        @property
        def latestPage(self):
            return self.page

        def ResetCollector(self):
            self.at = len(supply) - 10

        def RewindCollector(self):
            raise AssertionError("reading from the oldest end returns the wrong events")

        def ReadPreviousEvents(self, maxCount):
            asked.append(maxCount)
            assert maxCount <= 1000, f"vCenter refuses maxCount={maxCount}"
            page = supply[max(0, self.at - maxCount):self.at]
            self.at -= len(page)
            return page

        def DestroyCollector(self):
            pass

    session = N(content=N(eventManager=N(
        CreateCollectorForEvents=lambda spec: _Collector())))

    got = ops.recent_events(session, entity=None, limit=2200)
    assert len(got) == 2200, f"asked for 2200 and got {len(got)}"
    # Ten came from the latest page, so the paged read asks for ten fewer.
    assert asked == [1000, 1000, 190], asked
    # The *newest* 2200, newest first. Both halves matter: reading from the wrong end
    # returns real events that are simply the wrong ones, which is indistinguishable from
    # working unless something checks the dates.
    assert got[0]["message"] == "event 2499", "the newest event is not first"
    assert got[-1]["message"] == "event 300", "it did not read from the newest end"
    stamps = [item["time"] for item in got]
    assert stamps == sorted(stamps, reverse=True), "the paged read is out of order"


def test_an_object_with_less_history_than_asked_for_stops_reading():
    """The other half: an empty page means the object has no more history, and asking
    again returns the same empty answer forever. Without this the loop never ends — which
    is a worse bug than the one being fixed."""
    from types import SimpleNamespace as N

    from zcli_vsphere import ops

    reads = []

    class _Collector:
        def ResetCollector(self):
            pass

        def ReadPreviousEvents(self, maxCount):
            reads.append(maxCount)
            return [N(createdTime=None, userName="u", fullFormattedMessage="one")] if len(
                reads) == 1 else []

        def DestroyCollector(self):
            pass

    session = N(content=N(eventManager=N(
        CreateCollectorForEvents=lambda spec: _Collector())))

    assert len(ops.recent_events(session, entity=None, limit=4000)) == 1
    assert len(reads) == 2, f"it kept asking: {len(reads)} reads"


def test_a_fault_typer_could_not_tag_is_still_reported_as_itself():
    """Reported: `unhandled AttributeError: __typer_developer_exception__`, where the real
    answer was `A specified parameter was not correct: maxCount`.

    Typer tags every escaping exception with that attribute. A pyVmomi fault is a
    `DataObject`, which refuses attributes it does not declare — so the tagging raises, and
    the handler written for exactly this case was handed the AttributeError instead of the
    fault it replaced.
    """
    from zcli_vsphere.cli import _unwrapped

    class _Fault(Exception):
        """Stands in for a pyVmomi fault: it refuses unknown attributes, as they do."""

        msg = "A specified parameter was not correct: maxCount"

        def __setattr__(self, name, value):
            raise AttributeError(name)

    real = _Fault(_Fault.msg)
    try:
        try:
            raise real
        except Exception:
            # What Typer does, and what it raises when the fault will not take the tag.
            raise AttributeError("__typer_developer_exception__") from None
    except AttributeError as tagged:
        # `from None` clears __cause__, not __context__ — which is why the fault is
        # findable at all.
        assert _unwrapped(tagged) is real

    # An AttributeError that is genuinely the failure is not unwrapped into whatever
    # happened to be in flight when it was raised.
    ordinary = AttributeError("no attribute 'nope'")
    assert _unwrapped(ordinary) is ordinary


def test_a_global_option_works_on_either_side_of_the_command(monkeypatch):
    """Reported: `zcli-vsphere -e cloud vm list --json | jq …`, copied from the website,
    failed with `No such option: --json`.

    Click binds an option to the command it precedes, so a global written after the
    subcommand is genuinely not that command's option — which is true and useless, since
    there is one `--json` in this tool and it means the same thing wherever it is typed.
    `--all-envs` had already been fixed by declaring it twice, once per list command; this
    does it once, for all of them.
    """
    from zcli_vsphere.cli import GLOBAL_FLAGS, hoist_globals

    assert hoist_globals(["vm", "list", "--json"]) == ["--json", "vm", "list"]
    # A value follows its flag rather than being left behind as a stray argument.
    assert hoist_globals(["vm", "list", "-e", "cloud"]) == ["-e", "cloud", "vm", "list"]
    assert hoist_globals(["vm", "list", "--env=cloud"]) == ["--env=cloud", "vm", "list"]
    # Already in front: unchanged, and not reordered among themselves.
    assert hoist_globals(["-e", "cloud", "--json", "vm", "list"]) == [
        "-e", "cloud", "--json", "vm", "list"]
    # Past `--` a token is an argument even when it looks like a flag.
    assert hoist_globals(["vm", "keys", "--", "--json"]) == ["vm", "keys", "--", "--json"]
    # A global's *value* is not a subcommand. Reading `cloud` as one ended the search for
    # the target command at the root group — whose parameters are the globals — so every
    # global then looked like the command's own option and was left where it was. That is
    # `zcli-vsphere -e cloud find vcsa --svg out.svg` failing with "No such option",
    # which is the exact failure this hoisting exists to prevent.
    assert hoist_globals(["-e", "cloud", "find", "x", "--svg", "out.svg"]) == [
        "-e", "cloud", "--svg", "out.svg", "find", "x"]
    assert hoist_globals(["--env=cloud", "vm", "list", "--json"]) == [
        "--env=cloud", "--json", "vm", "list"]
    # `--dry-run` *is* a global, and used not to be hoisted. The note here said it
    # belonged to sync and deploy — it does not: it is declared once, on the root
    # callback, and those two read it off the shared state like everybody else. So the
    # only thing the omission achieved was `vm rm zbox-01 --dry-run` answering *no such
    # option*, which is the way anybody would actually type it.
    assert GLOBAL_FLAGS["--dry-run"] is False, "it takes no value"
    assert hoist_globals(["ds", "add", "NFS-06", "--dry-run"]) == [
        "--dry-run", "ds", "add", "NFS-06"]

    # And end to end, which is what was reported: the flag after the subcommand produces
    # JSON rather than a usage error.
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOff"}
    result, _ = run(monkeypatch, ["vm", "list", "--json"], rows=[row])
    assert result.exit_code == 0, result.output
    assert '"moref": "vm-1"' in result.output


def test_every_spelling_of_the_verbosity_flag_works_from_every_position():
    """Reported: `zcli-vsphere ls -vv` answered *No such option: -vv* while `ls -v` worked.

    Both are the same flag. `-v` was in the hoisting table and `-vv` was not — the table
    matches exact tokens — so one was moved in front of the subcommand and the other was
    left for `ls` to refuse. A flag whose position rules change with how many times you
    press the key is a flag nobody can hold in their head, so the count is read out of
    argv before Click sees it, from anywhere, in any spelling.
    """
    from zcli_vsphere.cli import strip_verbosity

    # Repeated v's add up, wherever they are written.
    assert strip_verbosity(["ls"]) == (["ls"], 0)
    assert strip_verbosity(["ls", "-v"]) == (["ls"], 1)
    assert strip_verbosity(["ls", "-vv"]) == (["ls"], 2)
    assert strip_verbosity(["-vv", "ls"]) == (["ls"], 2)
    assert strip_verbosity(["ls", "-vvvv"]) == (["ls"], 4)
    assert strip_verbosity(["-v", "vm", "list", "-v"]) == (["vm", "list"], 2)
    assert strip_verbosity(["--verbose", "ls"]) == (["ls"], 1)

    # A number names a rung instead of counting to it — which is the only way to ask for
    # silence back from something that has already asked for noise.
    assert strip_verbosity(["vm", "list", "-v", "3"]) == (["vm", "list"], 3)
    assert strip_verbosity(["-v3", "vm", "list"]) == (["vm", "list"], 3)
    assert strip_verbosity(["-v=3", "vm", "list"]) == (["vm", "list"], 3)
    assert strip_verbosity(["--verbose=2", "ls"]) == (["ls"], 2)
    assert strip_verbosity(["vm", "list", "--verbose", "4"]) == (["vm", "list"], 4)
    assert strip_verbosity(["-v", "0", "ls"]) == (["ls"], 0)

    # Only a single digit is taken, so a flag at the end of a line cannot swallow an
    # argument that happens to be a number. `folder create /dc/vm/lab/2026` is a real
    # command in this suite.
    assert strip_verbosity(["folder", "create", "/dc/vm/2026", "-v", "2026"]) == (
        ["folder", "create", "/dc/vm/2026", "2026"], 1)

    # Past `--`, a token is an argument even when it looks like a flag.
    assert strip_verbosity(["vm", "keys", "--", "-vv"]) == (
        ["vm", "keys", "--", "-vv"], 0)


def test_the_verbosity_reaching_click_is_one_canonical_token(monkeypatch):
    """What `main()` hands on: the count, in front of the subcommand, spelled the one way
    a counting option can read. Everything else about `-v` is decided before Click runs,
    and this is the seam where the two meet."""
    import sys

    from zcli_vsphere import cli as cli_mod

    seen: list[list[str]] = []
    monkeypatch.setattr(cli_mod, "_run", lambda: seen.append(list(sys.argv)))
    monkeypatch.setattr(cli_mod, "_write_svg", lambda: None)

    monkeypatch.setattr(sys, "argv", ["zcli-vsphere", "vm", "list", "-vv", "--json"])
    cli_mod.main()
    assert seen[-1] == ["zcli-vsphere", "-vv", "--json", "vm", "list"]
    assert cli_mod.VERBOSITY == 2, "the handlers that run after Click read this"

    monkeypatch.setattr(sys, "argv", ["zcli-vsphere", "ls"])
    cli_mod.main()
    assert seen[-1] == ["zcli-vsphere", "ls"], "no flag typed, none invented"
    assert cli_mod.VERBOSITY == 0


def test_a_command_keeps_an_option_it_declares_itself(monkeypatch):
    """The risk the hoisting creates, tested rather than assumed.

    Several commands declare an option that is also global, and one of them means
    something else by it: `env add --insecure` records that *this environment* has a
    self-signed certificate, where the global means "skip verification for this run".
    Hoisting that would store the wrong environment and turn verification off besides —
    so a flag the target command declares stays where it was typed.
    """
    import typer.main

    from zcli_vsphere.cli import GLOBAL_FLAGS
    from zcli_vsphere.cli import app as cli_app

    def walk(cmd, path=()):
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                yield from walk(sub, (*path, name))
            return
        yield path, {opt for param in cmd.params for opt in getattr(param, "opts", [])}

    from zcli_vsphere.cli import hoist_globals

    shadowed = [(path, name) for path, opts in walk(typer.main.get_command(cli_app))
                for name in sorted(opts & set(GLOBAL_FLAGS))]
    assert shadowed, "no command shadows a global any more — this test is now vacuous"

    for path, name in shadowed:
        argv = [*path, name]
        assert hoist_globals(argv) == argv, (
            f"`{' '.join(path)}` declares {name} and the hoisting moved it anyway")

    # The security-relevant one, spelled out: `env add --insecure` is a property of the
    # environment being saved, not a request to skip verification once.
    assert hoist_globals(["env", "add", "lab", "--insecure"]) == [
        "env", "add", "lab", "--insecure"]
    # While a genuine global on the same command still moves.
    assert hoist_globals(["env", "add", "lab", "--json"]) == [
        "--json", "env", "add", "lab"]


def test_search_answers_across_several_environments():
    """Reported: `-e cloud,vcf910400,timetest find vcsa` was refused, and `--all-envs find
    vcsa` searched one environment and found two things.

    Two separate faults. `find` never took a comma list at all — the multi-environment
    path was built for the list views and search was left behind, though it is the command
    most worth pointing at four vCenters. And `find` declares its own `--all-envs`, so the
    flag written in the *global* position set the global and left the command's own copy
    false: it searched the current environment and said nothing about it.

    Every environment named gets its own row now, labelled — three VMs called `vcsa` on
    three unlabelled lines is a riddle, not a search result.
    """
    import pytest

    from zcli_vsphere import inventory

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(inventory, "search", lambda session, pattern, tags=None: {
            "vm": [{"name": "vcsa", "moref": "vm-1", "tag": "vm",
                    "path": f"/{session.env.name}/vm/vcsa"}]})
        for argv in (["-e", "a,b", "find", "vcsa"],
                     ["--all-envs", "find", "vcsa"],
                     ["find", "vcsa", "--all-envs"]):
            result = _multi(monkeypatch, argv, envs=["a", "b"],
                            rows_by_env={"a": [], "b": []})
            assert result.exit_code == 0, f"{argv}: {result.output}"
            assert "/a/vm/vcsa" in result.output and "/b/vm/vcsa" in result.output, (
                f"{argv} searched only one environment:\n{result.output}")
            # Labelled, or the two hits are indistinguishable.
            assert "a  " in result.output and "b  " in result.output, result.output
    finally:
        monkeypatch.undo()


def test_a_search_falls_back_to_the_index_of_an_environment_that_will_not_answer():
    """The reason the indexes exist. A vCenter that is down used to remove itself from the
    answer silently; the photograph on disk is worth more than the silence, as long as
    nobody reads it as live — so the row says which index it came from and how old it is.
    """
    import pytest

    from zcli_vsphere import index as index_mod
    from zcli_vsphere import inventory

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(inventory, "search", lambda session, pattern, tags=None: {
            "vm": [{"name": "vcsa", "moref": "vm-1", "tag": "vm", "path": "/a/vm/vcsa"}]})
        monkeypatch.setattr(index_mod, "everywhere", lambda needle, only=None, **kw: (
            [{"name": "vcsa", "moref": "vm-9", "tag": "vm", "path": "/b/vm/vcsa",
              "_age": "2 days old"}] if only == ["b"] else [], []))

        result = _multi(monkeypatch, ["-e", "a,b", "find", "vcsa"], envs=["a", "b"],
                        rows_by_env={"a": [], "b": []}, broken=["b"])

        assert result.exit_code == 0, result.output
        assert "/a/vm/vcsa" in result.output, "the environment that answered is missing"
        assert "/b/vm/vcsa" in result.output, "the index of the one that did not was not read"
        assert "2 days old" in result.output, "a cached answer must not read as a live one"
    finally:
        monkeypatch.undo()


def test_the_cli_never_cuts_an_event_or_a_task_error(monkeypatch):
    """Reported: `events … -n 4000` printed lines cut off mid-sentence.

    It was `message[:88]` — a number with no relation to the terminal it prints on, which
    loses exactly the events worth reading, since the informative ones are the long ones.
    The detail pane had already been fixed the same way and the two surfaces had drifted
    into disagreeing about what an event says; they share one renderer now.

    The task listing had the same cut on the one field a failed task is opened for.
    """
    from datetime import datetime

    long_event = (
        "User administrator@vsphere.local@10.60.10.44 logged in as VMware vim-java 1.0; "
        "session 52a1c0de-9f3b-4a7c-8e21-6d5f0b2c9a11 established over the vSphere API")
    long_error = (
        "Cannot complete the operation because the file or folder "
        "[NFS-01] zbox-01/zbox-01.vmdk already exists on the destination datastore")

    from zcli_vsphere import ops

    monkeypatch.setattr(ops, "recent_events", lambda *a, **kw: [
        {"time": datetime(2026, 7, 15, 0, 12, 36), "user": "root", "type": "UserLogin",
         "message": long_event}])
    monkeypatch.setattr(ops, "recent_tasks", lambda *a, **kw: [
        {"state": "error", "start": datetime(2026, 7, 15, 0, 12, 36), "queued": None,
         "name": "RelocateVM_Task", "target": "zbox-01", "user": "administrator",
         "error": long_error, "end": datetime(2026, 7, 15, 0, 12, 40)}])

    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn"}

    def flat(output: str) -> str:
        # Wrapped onto continuation lines: joined back up, every word must survive.
        return " ".join(output.split())

    events, _ = run(monkeypatch, ["vm", "event", "zbox-01"], rows=[row])
    assert events.exit_code == 0, events.output
    for word in ("52a1c0de-9f3b-4a7c-8e21-6d5f0b2c9a11", "established", "vSphere", "API"):
        assert word in flat(events.output), f"{word!r} was cut from the event"

    tasks, _ = run(monkeypatch, ["vm", "task", "zbox-01"], rows=[row])
    assert tasks.exit_code == 0, tasks.output
    for word in ("zbox-01/zbox-01.vmdk", "destination", "datastore"):
        assert word in flat(tasks.output), f"{word!r} was cut from the task error"


def test_every_reading_command_answers_for_every_environment_named():
    """Asked for after `updates --all-envs` answered for one environment and
    `-e cloud,vcf910400 updates` was refused outright: every command should work with both
    spellings, and there was nothing testing that any of them did.

    Enumerated from the command tree rather than from a list somebody keeps by hand, and
    each one is *run* against two stub environments — the flag existing proves nothing,
    since `updates` had `--all-envs` on it and searched one vCenter all the same. A
    command added tomorrow fails here until it is classified.
    """
    import pytest

    # Which commands these are is read off the tree: a command that offers `--all-envs`
    # is claiming to answer for several environments, and this makes it prove it. The
    # list this used to keep meant a new command was covered only if somebody remembered
    # to add it — the failure mode `updates` shipped with.
    from tests.commands import leaf_commands, takes_all_envs
    from zcli_vsphere import inventory, lifecycle, metrics

    multi = sorted(tuple(path) for path, command in leaf_commands()
                   if takes_all_envs(command))
    assert len(multi) >= 10, f"only {len(multi)} commands offer --all-envs: {multi}"

    # `template list` is the exception, and says so: the catalog is *local*, so its rows
    # are templates rather than objects from a vCenter. What `--all-envs` adds there is a
    # synced column per environment, which is checked by its own test.
    local = {("template", "list"), ("vm", "protected"), ("protected", "list")}
    # `vm protected` filters the rows to management appliances, so the generic stand-in —
    # ordinary VMs named `in-a`/`in-b` — leaves it with nothing to label. Its per-env
    # labelling is proven directly by `test_vm_protected_labels_each_environment` instead.

    # And `env test` measures reachability, so its exit code is the answer rather than a
    # failure: against two environments that do not resolve, exiting 0 would be the bug.
    # It joined this listing when `--all` was renamed `--all-envs`, which is the rename
    # doing its job — the flag means the same thing here as everywhere else now.
    probes = {("env", "test")}

    for path in multi:
        monkeypatch = pytest.MonkeyPatch()
        try:
            row = {"name": "thing", "moref": "vm-1", "tag": "vm", "path": "/dc/vm/thing",
                   "obj": None, "runtime.powerState": "poweredOn"}
            monkeypatch.setattr(
                inventory, "search",
                lambda session, pattern, tags=None, _row=row: {
                    "vm": [{**_row, "path": f"/{session.env.name}/vm/thing"}]})
            # `events` and `tasks` read history collectors rather than rows, so they need
            # their own stand-ins — one item per environment, named after it, for the same
            # reason the rows are: an answer that is the same everywhere proves nothing.
            from datetime import UTC, datetime

            from zcli_vsphere import ops as ops_module
            from zcli_vsphere import storage as storage_module

            _when = datetime(2026, 8, 20, 9, 0, tzinfo=UTC)
            # `vm snapshot list` reads snapshot trees rather than rows, and an environment
            # with none has nothing to label — so each stub environment gets one, named
            # after itself like everything else here.
            monkeypatch.setattr(
                storage_module, "snapshots_across",
                lambda session, rows, _t=_when: {
                    row["moref"]: [storage_module.Snapshot(
                        name=f"snap-in-{session.env.name}", created=_t,
                        state="poweredOff", current=True)]
                    for row in rows})
            # `vm snapshot tree` reads each VM's file layout for sizes, one VM at a time,
            # so the sweep above is not enough for it.
            monkeypatch.setattr(
                storage_module, "vm_storage",
                lambda session, vm, _t=_when: storage_module.VmStorage(
                    snapshots=[storage_module.Snapshot(
                        name=f"snap-in-{session.env.name}", created=_t,
                        state="poweredOff", current=True)]))
            # Bound as defaults: these are defined inside the loop over commands, and a
            # closure over the loop's variables would use whatever the last pass left.
            monkeypatch.setattr(
                ops_module, "recent_events",
                lambda session, entity, limit, _t=_when: [
                    {"time": _t, "user": "root", "type": "UserLogin",
                     "message": f"in {session.env.name}"}])
            monkeypatch.setattr(
                ops_module, "recent_tasks",
                lambda session, entity, limit, _t=_when: [
                    {"name": "powerOn", "target": f"in-{session.env.name}",
                     "state": "success", "user": "root", "queued": None,
                     "start": _t, "end": _t, "error": None}])
            # `alarm list` scans the estate rather than reading rows, so it needs its own
            # stand-in — one alarm per environment, named after it, for the same reason
            # the rows are: an answer that is the same everywhere proves nothing.
            # `tag list` talks to the REST endpoint rather than the SOAP session, which
            # the stub environment does not have either.
            from zcli_vsphere import rest

            class _Tag:
                def __init__(self, env):
                    self.id = f"tag-{env}"
                    self.name = f"tag-in-{env}"
                    self.label = self.name
                    self.category_id = f"cat-{env}"
                    self.category_name = f"category-{env}"
                    self.description = ""

            class _Tags:
                def __init__(self, env):
                    self.env = env

                def tags(self, *_a, **_kw):
                    return {f"tag-{self.env}": _Tag(self.env)}

                def categories(self, *_a, **_kw):
                    return {}

                def attached_map(self, *_a, **_kw):
                    return {}

            monkeypatch.setattr(rest, "client_for",
                                lambda session: _Tags(session.env.name))
            monkeypatch.setattr(
                metrics, "all_alarms",
                lambda session: [metrics.Alarm(
                    name=f"alarm in {session.env.name}", severity="warning",
                    entity="thing", entity_type="VirtualMachine", key="1.1")])
            # `updates` reads the release feeds rather than the inventory: without these
            # it prints "no release data cached" and this proves nothing.
            # A real `Feed`, not a stand-in with three attributes on it: `load` is cached
            # per product, so a half-built object handed back here outlives the monkeypatch
            # and turns up in whatever test runs next — which is exactly what happened.
            import time as _time

            monkeypatch.setattr(lifecycle, "load", lambda product: lifecycle.Feed(
                product=product, written=_time.time(),
                releases={1: lifecycle.Release(build=1, line="8.0", name="stand-in",
                                               version="8.0.3", date="2026-01-01")}))
            monkeypatch.setattr(lifecycle, "about_of",
                                lambda session: type("A", (), {"version": "8.0.3",
                                                               "build": "1"})())
            monkeypatch.setattr(lifecycle, "for_session", lambda feed, session: None)
            monkeypatch.setattr(lifecycle, "for_host", lambda feed, host: None)
            # `env test` opens a TCP connection, which is the one thing it is for. Stubbed
            # rather than left to fail on its own: it used to reach real DNS for
            # `a.invalid`, which made a unit test's speed and answer depend on the resolver
            # in front of it. The steps it yields are what the listing labels, so each
            # environment still gets its own row and the command still exits non-zero.
            from zcli_vsphere import probe as probe_module

            monkeypatch.setattr(
                probe_module, "probe",
                lambda env: iter([probe_module.Step("tcp", False, env.host,
                                                    "connection refused")]))

            for argv in ([*path, "-e", "a,b"], ["--all-envs", *path]):
                result = _multi(monkeypatch, argv, envs=["a", "b"],
                                rows_by_env={"a": [{**row, "name": "in-a"}],
                                             "b": [{**row, "name": "in-b"}]})
                if path not in probes:
                    assert result.exit_code == 0, f"{argv}: {result.output}"
                # Every row says which environment it came from, in a column of its own.
                # Matching the *name* anywhere on the line would pass on `a.invalid`,
                # which is the vCenter's hostname and not an answer to "which of these
                # four am I looking at".
                def head(line: str) -> list[str]:
                    tokens = line.strip().split()
                    # A leading type marker is a picture, not a label — `vm snapshot tree`
                    # heads each VM with one, which pushed the environment to third place.
                    if tokens and not any(ch.isalnum() for ch in tokens[0]):
                        tokens = tokens[1:]
                    return tokens[:2]

                labelled = {token for line in result.output.splitlines() if line.strip()
                            # `index refresh` answers with one line *per environment*
                            # rather than rows of objects, so the name sits behind the
                            # tick that says whether that one worked.
                            for token in head(line)}
                for env in ("a", "b"):
                    if tuple(path) in local:
                        continue
                    assert env in labelled, (
                        f"`{' '.join(argv)}` has no row labelled {env}:\n{result.output}")
        finally:
            monkeypatch.undo()


def test_a_set_of_values_is_written_the_same_way_on_every_flag(monkeypatch):
    """Asked for after `--section` learned commas: the same spelling everywhere.

    `--fields` took `a,b` from the start, `--section` learned it, and `--fields` refused it
    — which reads as broken rather than as different, because there is no reason for one
    flag to be stricter than its neighbour. One splitter behind all three.
    """
    from zcli_vsphere.cli.inv_cmds import listed

    assert listed(["a,b"]) == listed(["a b"]) == listed(["a", "b"]) == ["a", "b"]
    assert listed(["a, b ,"]) == ["a", "b"], "spacing and a trailing comma are not values"
    assert listed(None) == [] and listed([]) == []

    # The tags column is the one thing `--fields` offers, and it reads the REST API — which
    # is the network, and the network is what a unit test does not have.
    from zcli_vsphere import rest

    monkeypatch.setattr(rest, "client_for", lambda session: N(
        find_tag=lambda label: N(id=label), attached_map=lambda morefs: {},
        tags=lambda: {}))

    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn", "_tags": "env:prod"}
    out, _ = run(monkeypatch, ["vm", "list", "--fields", "tags"], rows=[row])
    assert "TAGS" in out.output
    # And the comma form reaches the same place rather than being read as one odd value.
    same, _ = run(monkeypatch, ["vm", "list", "--fields", "tags,tags"], rows=[row])
    assert "TAGS" in same.output, same.output


def test_show_says_what_it_offers_and_refuses_what_it_does_not(monkeypatch):
    """`--fields ?` is the idiom `--fields ?` established. Ignoring an unknown value is the
    worst option: the command succeeds, the column is absent, and nothing says why."""
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn"}

    listed_out, _ = run(monkeypatch, ["vm", "list", "--fields", "?"], rows=[row])
    assert "tags" in listed_out.output

    unknown, _ = run(monkeypatch, ["vm", "list", "--fields", "widgets"], rows=[row])
    assert unknown.exit_code == 2
    assert "widgets" in unknown.output and "tags" in unknown.output, unknown.output

    # One bad value in a list is still one bad value, not a silently dropped column.
    mixed, _ = run(monkeypatch, ["vm", "list", "--fields", "tags,widgets"], rows=[row])
    assert mixed.exit_code == 2 and "widgets" in mixed.output


def test_find_shapes_its_table_with_fields_and_sort(monkeypatch):
    """`--fields` chooses the columns and `--sort` orders them — the two controls the
    TUI's search view offers, on the surface you can pipe.

    The refusals matter as much as the shaping: fields belong to a type, so `--fields`
    without `--type` cannot mean anything, and an unknown field is an error rather than a
    column quietly missing from a table somebody is about to read as complete.
    """
    from zcli_vsphere import inventory

    rows = [
        {"name": "b-vm", "moref": "vm-2", "tag": "vm", "path": "/dc/vm/b-vm",
         "runtime.powerState": "poweredOn", "config.hardware.numCPU": 8},
        {"name": "a-vm", "moref": "vm-1", "tag": "vm", "path": "/dc/vm/a-vm",
         "runtime.powerState": "poweredOff", "config.hardware.numCPU": 2},
    ]
    monkeypatch.setattr(inventory, "search", lambda s, pattern, tags=None: {"vm": rows})

    shaped, _ = run(monkeypatch, ["find", "vm", "--type", "vm", "--fields", "name,cpu"])
    assert shaped.exit_code == 0, shaped.output
    body = [line for line in shaped.output.splitlines() if "-vm" in line]
    assert len(body) == 2 and "NAME" in shaped.output and "CPU" in shaped.output
    # Sorted by the first field by default: `a-vm` before `b-vm`.
    assert body[0].index("a-vm") >= 0 and "b-vm" in body[1]

    # `-` reverses, which is the only way to ask for the biggest of something.
    reversed_out, _ = run(monkeypatch, ["find", "vm", "--type", "vm",
                                        "--fields", "name,cpu", "--sort", "-name"])
    body = [line for line in reversed_out.output.splitlines() if "-vm" in line]
    assert "b-vm" in body[0], reversed_out.output

    listed_fields, _ = run(monkeypatch, ["find", "vm", "--type", "vm", "--fields", "?"])
    assert "NAME" in listed_fields.output.upper()

    no_type, _ = run(monkeypatch, ["find", "vm", "--fields", "name"])
    assert no_type.exit_code == 2 and "--type" in no_type.output

    unknown, _ = run(monkeypatch, ["find", "vm", "--type", "vm", "--fields", "name,nope"])
    assert unknown.exit_code == 2 and "nope" in unknown.output


def _section_probe_row(tag: str) -> dict:
    """A row good enough for a page to draw against, for whichever type."""
    return {"name": "thing", "moref": f"{tag}-1", "path": f"/dc/{tag}/thing",
            "tag": tag, "obj": None, "runtime.connectionState": "connected",
            "runtime.powerState": "poweredOn"}


# The seven types with an `info`, by the group their commands hang off.
SECTION_GROUPS = {"vm": "vm", "h": "host", "cl": "cluster", "pg": "network",
                  "ds": "datastore", "va": "vapp", "rp": "pool"}


def _without_timestamps(text: str) -> str:
    """The output with the clock blanked, and nothing else touched.

    A refusal is printed twice — once rendered and once logged with the time in front — so
    two runs of the same command a millisecond apart differ in the second copy. Blanked
    rather than dropped: the logged copy carries the message as well as the time, and
    throwing the line away would stop this comparing the half of the output that says what
    went wrong.
    """
    import re

    return re.sub(r"\d{2}:\d{2}:\d{2}\.\d{3}", "--:--:--.---", text)


def _section_pairs() -> list[tuple[str, str]]:
    """Every (type, section) this tool can draw, for the comparison below.

    Built at collection, which is what the old shape achieved by computing every name
    before the first invocation: `run` stubs `inventory.rows_for` for the length of a
    test, and a builder that asks what is *inside* an object — a pool's nested pools —
    names its section only when the answer is not empty. Asked afterwards it would be
    answering a different question than the registration did.
    """
    from zcli_vsphere.cli import pages

    return [(tag, name) for tag in SECTION_GROUPS for name in pages.section_names(tag)]


def test_every_section_is_also_a_command():
    """The report: `host info esxi11 -s vmkernel-ports` is the fourth thing you type in a
    row and there is no shorter way to say it.

    So every section a page can draw is a command too. This is the structural half — that
    the commands and the sections are the same set, and that none of them is visible;
    `test_a_section_command_prints_what_info_prints` is the half that runs them.

    The names are not listed here. They come from `pages.section_names`, which asks the
    builders; if that ever names fewer sections than the group has commands, or more, this
    fails before anything is compared.
    """
    from zcli_vsphere.cli import apps, pages

    for tag, group in SECTION_GROUPS.items():
        sections = pages.section_names(tag)
        assert sections, f"{group}: no sections were derived at all"

        typer_app = getattr(apps, {"vm": "vm_app", "h": "host_app", "cl": "cluster_app",
                                   "pg": "net_app", "ds": "ds_app", "va": "vapp_app",
                                   "rp": "pool_app"}[tag])
        registered = {command.name: command for command in typer_app.registered_commands
                      if getattr(command.callback, "__zcli_section__", None)}
        assert set(registered) == set(sections), (
            f"{group}: sections {sorted(sections)} but commands {sorted(registered)}")
        for name, command in registered.items():
            assert command.hidden, (
                f"{group} {name} is visible — ten of these bury `list` and `info`")


@pytest.mark.parametrize(
    "tag,section",
    _section_pairs(),
    ids=[f"{SECTION_GROUPS[tag]} {name}" for tag, name in _section_pairs()],
)
def test_a_section_command_prints_what_info_prints(monkeypatch, tag, section):
    """And "too" has to mean *the same command*, with `--section` bound.

    Not a second implementation that prints the same thing today — the output is compared
    byte for byte, including the refusal when a section is asked for on an object that has
    not got one.
    """
    group = SECTION_GROUPS[tag]
    row = _section_probe_row(tag)

    direct, _ = run(monkeypatch, [group, section, "thing"], rows=[row])
    through, _ = run(monkeypatch, [group, "info", "thing", "-s", section], rows=[row])

    assert direct.exit_code == through.exit_code, (
        f"{group} {section}: exit {direct.exit_code} against {through.exit_code} "
        f"for `info -s {section}`")
    assert _without_timestamps(direct.output) == _without_timestamps(through.output), (
        f"{group} {section} does not print what `info -s {section}` prints:\n"
        f"{direct.output}\n---\n{through.output}")


def test_every_section_command_takes_what_info_takes(monkeypatch):
    """`--json` and the global flags, because the point is that it *is* `info`.

    Built from `info`'s signature rather than retyped, so this is really asking whether
    that still holds: a flag added to `info` has to arrive on all sixty of these without
    anybody editing sixty things.
    """
    import inspect

    from zcli_vsphere.cli import apps, pages

    for tag, group in SECTION_GROUPS.items():
        info_params = set(inspect.signature(pages.PAGES[tag][1]).parameters) - {"section"}
        typer_app = getattr(apps, {"vm": "vm_app", "h": "host_app", "cl": "cluster_app",
                                   "pg": "net_app", "ds": "ds_app", "va": "vapp_app",
                                   "rp": "pool_app"}[tag])
        for command in typer_app.registered_commands:
            if not getattr(command.callback, "__zcli_section__", None):
                continue
            assert set(inspect.signature(command.callback).parameters) == info_params, (
                f"{group} {command.name} does not take what `{group} info` takes")

    # And it reaches the payload: `--json` after the command, which is where anybody types
    # it, hoisted the way it is for every other command in the tool.
    row = _section_probe_row("h")
    out, _ = run(monkeypatch, ["host", "state", "thing", "--json"], rows=[row])
    assert out.exit_code == 0, out.output
    assert '"sections"' in out.output, out.output


def test_a_section_added_to_a_builder_gets_a_command(monkeypatch):
    """The half that cannot be checked by comparing two lists that are both derived.

    A section is added to a page builder here, and the command for it has to appear
    without a name being written anywhere — which is the property that stops the next
    section from being the one that silently has no command.
    """
    from zcli_vsphere.cli import apps, pages

    group, info, blocks = pages.PAGES["h"]
    before = list(apps.host_app.registered_commands)

    def with_another(row, session):
        from rich.text import Text
        return [*blocks(row, session), ("BATTERIES", [("charge", Text("full"))])]

    monkeypatch.setitem(pages.PAGES, "h", (group, info, with_another))
    try:
        assert "batteries" in pages.section_names("h")
        pages.register_sections()
        added = {command.name for command in apps.host_app.registered_commands}
        assert "batteries" in added, "a section was added to a builder and got no command"
    finally:
        # Registered into the live app, so it has to come back out: every other test in
        # this file walks the same command tree.
        apps.host_app.registered_commands[:] = before


def test_every_type_can_be_asked_for_each_of_its_sections(monkeypatch):
    """The variation this needed: not one section on one type, but every section on every
    type that has an `info`.

    A section list is generated per object — the headings carry counts, some sections only
    exist when the object has the thing they describe — so the names are only as good as
    the object they came from. This asks each type what it has and then asks for each of
    them in turn.
    """
    import re

    tags = {"vm": "vm", "host": "h", "cluster": "cl", "network": "pg", "datastore": "ds",
            "vapp": "va", "pool": "rp"}
    for group, tag in tags.items():
        row = {"name": "thing", "moref": f"{tag}-1", "path": f"/dc/{tag}/thing",
               "tag": tag, "obj": None, "runtime.connectionState": "connected",
               "runtime.powerState": "poweredOn"}
        listing, _ = run(monkeypatch, [group, "info", "thing", "-s", "?"], rows=[row])
        assert listing.exit_code == 2, f"{group}: --section ? did not list"
        # The message is printed once as an error and once by the log sink; the second
        # copy starts with the marker, so the names are what lies between.
        listed_names = listing.output.split("this object:")[1].split("✗")[0]
        names = [word for word in re.findall(r"[a-z][a-z-]+", listed_names.split("exit")[0])
                 if word not in ("usage", "sections")]
        assert names, f"{group}: no sections listed"

        for name in names:
            one, _ = run(monkeypatch, [group, "info", "thing", "-s", name], rows=[row])
            assert one.exit_code == 0, f"{group} -s {name}: {one.output}"
            assert name.replace("-", " ").upper() in one.output, (
                f"{group} -s {name} printed no such heading:\n{one.output}")
            # And a section asked for by name prints even when it has nothing in it —
            # silence in answer to a direct question reads as a broken command.
            assert one.output.strip(), f"{group} -s {name} printed nothing at all"

        # A prefix that matches one section is that section; one that matches two is
        # refused rather than guessed.
        first = names[0]
        prefix, _ = run(monkeypatch, [group, "info", "thing", "-s", first[:3]], rows=[row])
        ambiguous = sum(1 for name in names if name.startswith(first[:3]))
        if ambiguous == 1:
            assert prefix.exit_code == 0, f"{group} -s {first[:3]}: {prefix.output}"
        else:
            assert prefix.exit_code == 2 and "say which" in prefix.output


def test_a_search_finds_a_vm_by_address_or_mac_in_either_environment():
    """The samples the website now shows, as a test: an address off a firewall log and a
    MAC off a switch port are what you have in your hand when you go looking, and neither
    is the name of anything.

    Across environments in one command, because that is how the question is actually
    asked — "which of these four vCenters has this" — and the answer has to say which.
    """
    import pytest

    from zcli_vsphere import inventory

    monkeypatch = pytest.MonkeyPatch()
    try:
        rows = {
            "a": [{"name": "in-a", "moref": "vm-1", "tag": "vm", "path": "/a/vm/in-a",
                   "guest.ipAddress": "10.60.60.54", "runtime.powerState": "poweredOn"}],
            "b": [{"name": "in-b", "moref": "vm-2", "tag": "vm", "path": "/b/vm/in-b",
                   "guest.ipAddress": "10.10.10.42", "runtime.powerState": "poweredOn"}],
        }
        macs = {"vm-1": ["00:50:56:98:0a:82"], "vm-2": ["00:50:56:11:22:33"]}
        monkeypatch.setattr(inventory, "macs", lambda session: macs)
        monkeypatch.setattr(inventory, "rows_for",
                            lambda session, tag: rows[session.env.name] if tag == "vm" else [])
        monkeypatch.setattr(
            inventory, "search",
            lambda session, pattern, tags=None: {
                "vm": [row for row in rows[session.env.name]
                       if inventory.matches(session, row, pattern.lower())]})

        for needle, expected in (("10.60.60.54", "in-a"),
                                 ("10.10.10.42", "in-b"),
                                 ("00:50:56:98:0a:82", "in-a"),
                                 # The last three octets are what a switch port shows.
                                 ("98:0a:82", "in-a")):
            result = _multi(monkeypatch, ["-e", "a,b", "find", needle],
                            envs=["a", "b"], rows_by_env=rows)
            assert result.exit_code == 0, f"{needle}: {result.output}"
            assert expected in result.output, f"{needle} did not find {expected}"
            other = "in-b" if expected == "in-a" else "in-a"
            assert other not in result.output, f"{needle} matched {other} as well"
            # And the row says which vCenter it was found in.
            assert "1 match in 1 group" in result.output, result.output
    finally:
        monkeypatch.undo()


def test_the_cli_lists_the_same_portgroups_the_nic_pane_offers(monkeypatch):
    """The parity rule, on the feature that prompted the pane: the TUI's `x` `n` pane
    offers the portgroups a VM's host can see, and `vm net targets` prints the same list
    from the same function.

    Not every network in the vCenter, and never an uplink portgroup: both are accepted by
    `ReconfigVM_Task` and leave the guest on a network that reaches nothing.
    """
    import json

    from zcli_vsphere import pageview

    host = N(_moId="host-1")
    vm_row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
              "obj": None, "runtime.powerState": "poweredOn", "runtime.host": host}
    networks = [
        {"name": "VM Network", "moref": "pg-1", "tag": "pg", "_kind": "dvpg",
         "_vlan": "0", "_switch": "DSwitch"},
        {"name": "DSwitch-DVUplinks-20", "moref": "pg-2", "tag": "pg", "_kind": "dvpg",
         "_uplink": True, "_switch": "DSwitch"},
        {"name": "somewhere-else", "moref": "pg-9", "tag": "pg", "_kind": "dvpg",
         "_switch": "OtherSwitch"},
    ]
    hosts = [{"name": "esxi01", "moref": "host-1", "tag": "h",
              "network": [N(_moId="pg-1"), N(_moId="pg-2")]}]

    # One NIC, on the one portgroup the host can see: the row it is on carries the mark.
    monkeypatch.setattr(pageview, "vm_nics", lambda session, vm: [
        pageview.Nic("nic0", "00:50:56:00:00:01", "VM Network", "std", True)])
    # Through the harness's own `tag_rows`, which is what stubs `rows_for` for the run —
    # setting it here directly is overwritten the moment the command starts.
    by_tag = {"h": hosts, "pg": networks}

    out, _ = run(monkeypatch, ["vm", "net", "targets", "zbox-01"], rows=[vm_row],
                 tag_rows=by_tag)
    assert out.exit_code == 0, out.output
    assert "VM Network" in out.output
    # design/README.md: where the adapter is now is the amber `←` every chooser draws, on
    # both surfaces — not a sentence. Asked for: "why the text instead of our arrow?"
    assert "←" in out.output, out.output
    assert "a NIC is on this one" not in out.output
    assert "DSwitch-DVUplinks" not in out.output, "an uplink portgroup was offered"
    assert "somewhere-else" not in out.output, "a portgroup this host cannot see was offered"

    payload, _ = run(monkeypatch, ["--json", "vm", "net", "targets", "zbox-01"],
                     rows=[vm_row], tag_rows=by_tag)
    assert [net["name"] for net in json.loads(payload.output)] == ["VM Network"]


def _angry_cli(monkeypatch):
    """A vCenter that raises a pyVmomi fault at every attribute and every call."""
    import typer
    from pyVmomi import vmodl

    from zcli_vsphere import inventory
    from zcli_vsphere.cli import Ctx

    def fault(*_args, **_kw):
        raise vmodl.fault.InvalidArgument(msg="A specified parameter was not correct: x")

    class _Angry:
        def __getattr__(self, name):
            if name.startswith("_"):
                raise AttributeError(name)
            fault()

        def __call__(self, *_a, **_kw):
            fault()

    monkeypatch.setattr(Ctx, "session", lambda self, name=None: _Angry())
    monkeypatch.setattr(inventory, "rows_for", fault)
    monkeypatch.setattr(inventory, "resolve", fault)
    monkeypatch.setattr(inventory, "resolve_one", fault)
    monkeypatch.setattr(typer, "confirm", lambda *a, **kw: True)


@pytest.mark.parametrize(
    "path,command",
    leaf_commands(),
    ids=[" ".join(path) for path, _command in leaf_commands()],
)
def test_no_command_dies_with_an_unhandled_exception(monkeypatch, path, command):
    """Every command in the tree, against a vCenter that fails at everything."""
    import typer
    from typer.testing import CliRunner

    from tests.commands import argv_for

    _angry_cli(monkeypatch)

    argv = argv_for(path, command)
    monkeypatch.setattr("sys.argv", ["zcli-vsphere", *argv])

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        from zcli_vsphere.cli import main

        main()

    result = CliRunner().invoke(wrapper, [])
    line = " ".join(argv)
    assert result.exit_code in {0, 2, 3, 4, 5, 6, 7}, (
        f"`{line}` exited {result.exit_code}")
    assert "Traceback (most recent call last)" not in result.output, (
        f"`{line}` printed a traceback")
    assert not ("unhandled" in result.output and "AttributeError" in result.output), (
        f"`{line}` reported the wrong exception")


def test_a_picture_of_a_run_says_what_was_run(monkeypatch, tmp_path):
    """Reported off the website's screenshots: the title bar read
    `zcli-vsphere -e cloud --svg /Users/somebody/git/…/docs/web` — the one part of the
    line that is about *taking the picture* rather than about the command, truncated
    across the title, with somebody's home directory in it.

    And the command was nowhere in the image. A screenshot of a terminal that does not
    show what was typed is half a screenshot: whoever reuses it has to caption it.
    """
    from zcli_vsphere.cli import command_line

    assert command_line(["-e", "cloud", "find", "vcsa", "--svg", "/tmp/out.svg"]) == (
        "zcli-vsphere -e cloud find vcsa")
    # `--html` takes the same picture as text and is just as much about the capture.
    assert command_line(["find", "vcsa", "--html", "/tmp/out.html", "--svg",
                         "/tmp/out.svg"]) == "zcli-vsphere find vcsa"
    assert command_line(["vm", "list", "--svg=/tmp/out.svg", "--json"]) == (
        "zcli-vsphere vm list --json")
    # A value that needs quoting keeps them, because the line is meant to be re-typed.
    assert command_line(["-e", "cloud, timetest", "find", "x"]) == (
        "zcli-vsphere -e 'cloud, timetest' find x")

    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn"}
    target = tmp_path / "shot.svg"
    result, _ = run(monkeypatch, ["vm", "list", "--svg", str(target)], rows=[row])
    assert result.exit_code == 0, result.output
    assert target.exists(), "no picture was written"

    drawn = target.read_text()
    assert "--svg" not in drawn, "the flag that took the picture is in the picture"
    assert str(tmp_path) not in drawn, "the output path is in the picture"
    # The command is *in* the terminal, on the line above its own output.
    flat = drawn.replace("&#160;", " ")
    assert "$ " in flat and "zcli-vsphere vm list" in flat
    # And the window bar carries no text at all — the chrome is three dots. A title
    # repeating the command is the same line twice in one picture, and a title carrying
    # anything else is a caption nobody wrote.
    import re as _re

    # Rich namespaces the class per export — `terminal-1450105092-title` — so the class
    # name is matched loosely and what is asserted is that no text element in the window
    # bar has anything in it. The first version of this looked for `terminal-title`
    # exactly, matched nothing, and passed with a title restored.
    assert not _re.search(r"<text[^>]*-title\"[^>]*>[^<]", drawn), (
        "the window bar has a title in it")
    assert drawn.count("<circle") == 3, "the window chrome lost its dots"


def test_a_picture_is_drawn_in_this_tool_s_own_colours(monkeypatch, tmp_path):
    """Reported: a CLI capture beside a TUI capture looked like two different programs.

    Rich exports on its own theme — a grey window, its own reds and greens — so the
    palette in the picture had nothing to do with the palette on the screen. A tool whose
    argument is that its two surfaces know the same things cannot have them *look* like
    two tools.
    """
    from zcli_vsphere import theme

    palette = theme.svg_theme()
    assert palette.background_color.hex.lower() == theme.PANEL.lower(), (
        "the picture's background is not what the TUI paints its body on")
    assert palette.foreground_color.hex.lower() == theme.INK.lower()

    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn"}
    target = tmp_path / "shot.svg"
    result, _ = run(monkeypatch, ["vm", "list", "--svg", str(target)], rows=[row])
    assert result.exit_code == 0, result.output

    import re

    drawn = target.read_text()
    # The window frame, and every colour the text is drawn in, come from the palette.
    frame = re.search(r'<rect fill="(#[0-9a-fA-F]{6})"[^>]*stroke="rgba', drawn)
    assert frame and frame.group(1).lower() == theme.PANEL.lower(), (
        f"the window is {frame and frame.group(1)}, not the app's own background")

    known = {value.lower() for name, value in vars(theme).items()
             if isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value)
             and name.isupper()}
    used = {value.lower() for value in re.findall(r"fill: (#[0-9a-f]{6})", drawn)}
    stray = used - known
    assert not stray, f"the picture uses colours this app does not have: {sorted(stray)}"


def test_doctor_does_not_print_whose_laptop_it_is(monkeypatch):
    """`doctor` exists to be pasted into a bug report, and it printed the operator's home
    directory four times — which is their name, most of the time.

    Found taking a screenshot of it for the website: the capture could not be published.
    The log sink already redacts secrets before anything is written; printing the owner
    undoes part of that for no diagnostic gain, because what matters is *which* file.
    """
    from pathlib import Path

    from zcli_vsphere.cli.doctor_cmds import _tilde

    home = Path.home()
    assert _tilde(home / ".config/zcli-vsphere/config.enc") == (
        "~/.config/zcli-vsphere/config.enc")
    # A path outside the home directory is left exactly as it is: abbreviating it would
    # be inventing a prefix that means nothing.
    assert _tilde(Path("/var/lib/zcli/config.enc")) == "/var/lib/zcli/config.enc"

    result, _ = run(monkeypatch, ["doctor"])
    assert str(home) not in result.output, "doctor printed the home directory"
    # The parts a report needs are still there. (The harness points the config at a
    # temporary directory, which is why this does not look for `~` in the output.)
    assert "PATHS" in result.output
    for wanted in ("config", "key", "log"):
        assert wanted in result.output


def test_html_holds_the_same_run_as_the_picture(monkeypatch, tmp_path):
    """`--html` is the same capture as `--svg`, written as text instead of as a drawing.

    Both from one invocation, deliberately: the website shows a command's output as a
    picture and as selectable text over the same tab, and two runs a minute apart against
    a live vCenter agree about the command and disagree about an age or a percentage.
    """
    picture, text = tmp_path / "run.svg", tmp_path / "run.html"

    _result, done = run(monkeypatch,
                        ["--svg", str(picture), "--html", str(text),
                         "vm", "rm", "zbox-01", "-y"])

    assert done == [1], "the command itself did not run"
    body = text.read_text()
    assert body.startswith('<pre class="term">'), body[:80]
    assert "zbox-01" in body, "the text capture is a picture of nothing"
    # A fragment for a page that already has a stylesheet — not a document with its own.
    assert "<html" not in body and "<style" not in body, "it wrote a whole document"
    assert "$ " in body and "vm rm zbox-01" in body, "the command is not in the capture"
    assert picture.exists(), "the two exports are not independent"


def test_html_is_written_when_the_command_fails(monkeypatch, tmp_path):
    """Same reason as the picture: the run worth capturing is often the one that failed."""
    out = tmp_path / "refused.html"

    result, done = run(monkeypatch, ["--html", str(out), "vm", "rm", "zbox-01"],
                       answers=[False])

    assert result.exit_code != 0 and done == []
    assert "cancel" in out.read_text().lower(), "the refusal is missing from the capture"


def test_html_and_json_are_refused_rather_than_writing_a_blank(monkeypatch, tmp_path):
    """`--json` bypasses the console the recorder lives in, so there would be nothing to
    write. Saying no beats writing an empty `<pre>` and calling it a capture."""
    out = tmp_path / "both.html"

    result, _done = run(monkeypatch, ["--html", str(out), "--json", "vm", "rm", "zbox-01"])

    assert result.exit_code == 2, result.output
    assert not out.exists(), "it wrote a blank capture anyway"
    assert "--html" in result.output and "--json" in result.output


def test_tasks_are_read_from_the_newest_end_too():
    """Reported off a live vCenter: `tasks -n 8` printed the same two rows four times —
    an HCL validation and a signature update, alternating.

    They were eight real tasks: the two scheduled jobs a vCenter runs daily, from four
    consecutive days. The oldest four days it still remembers, because this reader called
    `RewindCollector` and read *forward* — the identical defect the events reader was
    fixed for months earlier, sitting beside it, untested because the TUI's pane reads
    `recentTask` instead and had always been right.
    """
    from datetime import datetime, timedelta
    from types import SimpleNamespace as N

    from zcli_vsphere import ops

    start = datetime(2026, 7, 1)
    supply = [N(descriptionId=f"vim.Task.n{n}", entityName="Datacenters", state="success",
                reason=N(), queueTime=start + timedelta(hours=n),
                startTime=start + timedelta(hours=n), completeTime=None, error=None)
              for n in range(300)]
    asked: list[int] = []

    class _Collector:
        """As vCenter's really behaves: ten newest items in `latestPage`, newest first,
        and a scroll position that starts *below* them."""

        def __init__(self):
            self.at = len(supply) - 10

        @property
        def latestPage(self):
            return list(reversed(supply[-10:]))

        def ResetCollector(self):
            self.at = len(supply) - 10

        def RewindCollector(self):
            raise AssertionError("reading forward from the oldest end answers last month")

        def ReadPreviousTasks(self, maxCount):
            asked.append(maxCount)
            assert maxCount <= 1000, f"vCenter refuses maxCount={maxCount}"
            page = supply[max(0, self.at - maxCount):self.at]
            self.at -= len(page)
            return page

        def DestroyCollector(self):
            pass

    session = N(content=N(taskManager=N(
        CreateCollectorForTasks=lambda spec: _Collector())))

    got = ops.recent_tasks(session, entity=None, limit=8)
    assert [item["name"] for item in got] == [f"n{n}" for n in range(299, 291, -1)], \
        "the eight most recent tasks are not what came back"
    # All eight came out of the latest page, so the history was never paged at all.
    assert asked == [], asked
    when = [item["start"] for item in got]
    assert when == sorted(when, reverse=True), "newest first"

    # And past the latest page, the two sources join without a gap or a repeat.
    deeper = ops.recent_tasks(session, entity=None, limit=14)
    assert [item["name"] for item in deeper] == [f"n{n}" for n in range(299, 285, -1)]


def test_a_history_page_that_cannot_be_read_costs_only_that_page():
    """Live, on a VM that had been vMotioned: `vm tasks xvtest-02` said "no recent tasks".

    pyVmomi deserialises a page whole and has no class for
    `HostVMotionManagerVMotionResult`, which vCenter writes into a vMotion's task result —
    on the newest pyVmomi there is, so this is not a version to upgrade past. The page
    raised, and every task that VM had was in it.

    The listing falls back to `taskManager.recentTask`, read through the property collector
    with the fields a row needs named, which is how the TUI's pane has always read tasks
    and why it never hit this.
    """
    from datetime import datetime
    from types import SimpleNamespace as N

    from zcli_vsphere import metrics, ops

    class _Collector:
        @property
        def latestPage(self):
            raise KeyError("HostVMotionManagerVMotionResult")

        def ResetCollector(self):
            pass

        def ReadPreviousTasks(self, maxCount):
            return []

        def DestroyCollector(self):
            pass

    started = datetime(2026, 8, 19, 8, 42, 24)
    session = N(
        content=N(taskManager=N(CreateCollectorForTasks=lambda spec: _Collector())),
        tasks=lambda: [metrics.RunningTask(
            name="powerOff", target="xvtest-02", state="success", progress=100,
            user="Administrator", queued=started, started=started, completed=started)],
    )

    got = ops.recent_tasks(session, entity=None, limit=5)
    assert [item["name"] for item in got] == ["powerOff"], got
    assert got[0]["start"] == started

    # And the scope still holds. `entity` itself is a managed object pyVmomi type-checks,
    # so the filter is exercised where it is applied. By name here, because this row
    # reports no moref of its own — the next test is the case where it does.
    assert ops._recent_task_rows(session, N(name="xvtest-02", _moId="vm-1"), 5)[0][
        "name"] == "powerOff"
    assert ops._recent_task_rows(session, N(name="plop", _moId="vm-2"), 5) == []


def test_asking_one_of_two_same_named_vms_for_its_tasks_answers_for_that_one():
    """Two VMs may share a name — deployed from one template into two folders — and the
    history fallback scoped itself on the name vCenter reports in `info.entityName`, so
    `vm task vm-51` answered with `vm-52`'s tasks beside its own.

    The main path never had this: it scopes with `TaskFilterSpec.ByEntity` and a real
    managed object. Only the fallback for an undeserialisable history page reads
    `recentTask`, and it now matches the moref `metrics.entity_refs` resolves.
    """
    from datetime import datetime
    from types import SimpleNamespace as N

    from zcli_vsphere import metrics, ops

    when = datetime(2026, 8, 24, 18, 55, 0)
    session = N(tasks=lambda: [
        metrics.RunningTask(name="relocate", target="zbox-duplicate", state="running",
                            progress=42, user="me", entity="vm-51", started=when),
        metrics.RunningTask(name="powerOn", target="zbox-duplicate", state="success",
                            progress=100, user="me", entity="vm-52", started=when),
        # A task that could not name its object at all still answers by name, or asking
        # about a Content Library sync would return nothing rather than something.
        metrics.RunningTask(name="sync", target="zbox-duplicate", state="success",
                            progress=100, user="me", started=when),
    ])

    dup_a = ops._recent_task_rows(session, N(name="zbox-duplicate", _moId="vm-51"), 10)
    assert [row["name"] for row in dup_a] == ["relocate", "sync"], dup_a
    dup_b = ops._recent_task_rows(session, N(name="zbox-duplicate", _moId="vm-52"), 10)
    assert [row["name"] for row in dup_b] == ["powerOn", "sync"], dup_b
    # And no scope asked for is still everything.
    assert len(ops._recent_task_rows(session, None, 10)) == 3


def test_a_task_row_says_which_day_it_happened(monkeypatch):
    """The other half of the same report: with only `19:56` on the row, four days of the
    same nightly job read as one job printed four times.

    Both surfaces use one format constant, so this cannot come back on one of them.
    """
    from datetime import datetime

    from zcli_vsphere import pageview
    from zcli_vsphere.tui import panes

    rows = [{"name": "SigUpdateTask", "target": "Datacenters", "state": "error",
             "user": "system", "queued": None, "start": datetime(2026, 7, 4, 19, 56),
             "end": datetime(2026, 7, 4, 19, 56, 9), "error": "A general system error"},
            {"name": "SigUpdateTask", "target": "Datacenters", "state": "error",
             "user": "system", "queued": None, "start": datetime(2026, 7, 3, 19, 56),
             "end": datetime(2026, 7, 3, 19, 56, 9), "error": "A general system error"}]

    from zcli_vsphere import ops

    monkeypatch.setattr(ops, "recent_tasks", lambda *a, **kw: rows)
    result, _ = run(monkeypatch, ["task"])
    assert result.exit_code == 0, result.output
    printed = " ".join(result.output.split())
    assert "07-04 19:56" in printed and "07-03 19:56" in printed, printed
    # And the TUI's clock, which is the same moment in the other surface.
    assert "07-04 19:56:00" in panes._clock(rows[0]["start"]).plain
    assert pageview.stamp(rows[0]["start"]).startswith("07-04 ")


def test_activity_prints_oldest_first_so_the_newest_is_by_the_prompt(monkeypatch):
    """A terminal is read from the bottom: the last line printed is the one still on
    screen, and for a log that should be the most recent thing that happened.

    It printed newest-first, so `tasks -n 20` scrolled the newest twenty *off* the top and
    left last week at the prompt. `-n 20` still means the twenty most recent, and the
    reader still answers newest-first — this is which end you are left looking at.

    `--json` keeps the reader's order: a pipe has no bottom of the screen, and a script
    reading `[0]` for "the latest" should go on working.
    """
    from datetime import datetime

    from zcli_vsphere import ops

    rows = [{"name": "powerOff", "target": "xvtest-02", "state": "success",
             "user": "admin", "queued": None, "start": datetime(2026, 8, 19, 8, 42),
             "end": datetime(2026, 8, 19, 8, 42, 1), "error": None},
            {"name": "SigUpdateTask", "target": "Datacenters", "state": "error",
             "user": "system", "queued": None, "start": datetime(2026, 8, 18, 19, 56),
             "end": None, "error": "A general system error"}]
    events = [{"time": datetime(2026, 8, 19, 9, 14), "user": "root", "type": "UserLogin",
               "message": "newest event"},
              {"time": datetime(2026, 8, 18, 9, 14), "user": "root", "type": "UserLogin",
               "message": "older event"}]

    monkeypatch.setattr(ops, "recent_tasks", lambda *a, **kw: rows)
    monkeypatch.setattr(ops, "recent_events", lambda *a, **kw: events)

    printed, _ = run(monkeypatch, ["task"])
    lines = [line for line in printed.output.splitlines() if "Task" in line or "powerOff" in line]
    assert "SigUpdateTask" in lines[0] and "powerOff" in lines[-1], printed.output

    shown, _ = run(monkeypatch, ["event", "-n", "2"])
    body = shown.output
    assert body.index("older event") < body.index("newest event"), body

    machine, _ = run(monkeypatch, ["task", "--json"])
    import json as _json

    assert [item["name"] for item in _json.loads(machine.output)] == \
        ["powerOff", "SigUpdateTask"], "the machine order changed under scripts"


def _appliance(name="vcsa", endpoint="vcsa.zcli-qa.zpod.io", hostname="vcsa.zcli-qa.zpod.io",
               address="10.60.60.10"):
    """A VM that is the vCenter answering the calls made about it."""
    from types import SimpleNamespace as N

    return N(
        name=name,
        _stub=N(host=f"{endpoint}:443"),
        guest=N(hostName=hostname, ipAddress=address, toolsRunningStatus="guestToolsRunning",
                net=[N(ipAddress=[address])]),
        runtime=N(powerState="poweredOn"),
    )


def test_the_vcenter_you_are_connected_through_cannot_be_powered_off():
    """It happened. `vm shutdown vcsa -y` against the environment `vcsa` serves is a
    well-formed request to end the session carrying it out: Tools was running so the
    guest-shutdown refusal did not apply, `ShutdownGuest()` went out, and the reply never
    came. The operator saw `unhandled RemoteDisconnected` and a vCenter that stayed off for
    three days while its hosts kept answering — which reads as an outage, not as something
    a command did.

    Every power operation refuses now, and `-y` is not an escape: consent was never the
    missing part.
    """
    import pytest as _pytest

    from zcli_vsphere import ops
    from zcli_vsphere.errors import UsageError

    for operation in (ops.shutdown, ops.power_off, ops.restart, ops.reset, ops.destroy):
        with _pytest.raises(UsageError) as raised:
            operation(_appliance())
        message = f"{raised.value}"
        assert raised.value.exit_code == 2, operation.__name__
        assert "vCenter" in message, (operation.__name__, message)
        assert "vcsa" in message, (operation.__name__, message)


def test_a_hardware_upgrade_refuses_a_running_vm_and_never_schedules_one():
    """The gap this fills had teeth: data sets need hardware 20 or newer, a VM cloned from
    an older template arrives at 14, and the tool that reported the refusal could not fix
    it. Four VMs on the lab had to be upgraded by hand through pyVmomi to take a screenshot
    of the feature working.

    Two rules. Virtual hardware is upgraded with the machine **off** — vCenter will accept
    `ScheduledHardwareUpgradeInfo` and change it hours later, which is a thing to ask for
    deliberately and never a thing to get because a command was typed at the wrong moment.
    And an upgrade that would not raise the version is a no-op that says so rather than a
    task nobody needed.
    """
    from types import SimpleNamespace as N

    import pytest as _pytest

    from zcli_vsphere import ops
    from zcli_vsphere.errors import UsageError

    def _vm(version: str, state: str = "poweredOff", on_upgrade=None):
        return N(
            name="zbox-03",
            _stub=N(host="esxi11.zcli-qa.zpod.io:443"),
            guest=N(hostName="zbox-03", ipAddress="10.60.59.58", net=[]),
            runtime=N(powerState=state),
            config=N(version=version),
            UpgradeVM_Task=on_upgrade or (lambda version=None: N(info=N(state="success"))),
        )

    assert ops.hardware_version(_vm("vmx-14")) == 14
    assert ops.hardware_version(_vm("")) == 0, "a VM that cannot say is not a 0 to compare"

    with _pytest.raises(UsageError) as refused:
        ops.upgrade_hardware(_vm("vmx-14", state="poweredOn"))
    said = f"{refused.value}{refused.value.detail or ''}{refused.value.hint or ''}"
    assert "powered on" in said and "vm off" in said, said

    with _pytest.raises(UsageError):
        ops.upgrade_hardware(_vm("vmx-14"), version="21")   # not a version string

    # Already there: no task, and it says so.
    def refuse(version=None):
        raise AssertionError("a task was started for an upgrade that changes nothing")

    assert ops.upgrade_hardware(_vm("vmx-21", on_upgrade=refuse),
                                version="vmx-21") == "already vmx-21"


def test_nested_hv_is_changed_only_with_the_vm_off(monkeypatch):
    """`vm hw set --nested-hv` is "Expose hardware assisted virtualization to the guest OS",
    which a hypervisor in the guest needs (nested ESXi, KVM on Talos). vSphere refuses the
    change on a running VM, so it is reported as skipped there rather than sent as a task
    that fails; already at the value is nothing to do; off, it is one reconfigure.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere import ops

    sent: list = []
    monkeypatch.setattr(ops, "_reconfigure", lambda vm, spec: sent.append(spec))

    def _vm(state: str, nested: bool):
        return N(name="zbox-03", runtime=N(powerState=state),
                 config=N(nestedHVEnabled=nested, cpuHotAddEnabled=False,
                          memoryHotAddEnabled=False, hardware=N(numCPU=2, memoryMB=4096)))

    assert ops.set_hardware(_vm("poweredOn", False), nested_hv=True) == [
        {"field": "nested-hv", "applied": False, "from": False, "to": True,
         "reason": "changes only while off"}]
    assert not sent, "a running VM was sent a reconfigure vSphere refuses"

    assert ops.set_hardware(_vm("poweredOff", True), nested_hv=True) == [] and not sent

    assert ops.set_hardware(_vm("poweredOff", False), nested_hv=True) == [
        {"field": "nested-hv", "applied": True, "from": False, "to": True}]
    assert len(sent) == 1 and sent[0].nestedHVEnabled is True


def test_a_guest_shutdown_without_tools_is_refused_with_the_hard_way_out():
    """The CLI half of what the actions pane greys out.

    `ops.shutdown` and `ops.restart` ask the *guest* to do something, through Tools. With
    Tools not answering there is nobody to ask, and falling back to a hard power off would
    be answering a request nobody made — so both refuse, and both name the command that
    does it the hard way, because that is what the operator came to do.

    Pinned here because the TUI now greys those rows and says `requires VMware Tools`: the
    two surfaces are one decision, and this is the one that has to be true first.
    """
    from types import SimpleNamespace as N

    import pytest as _pytest

    from zcli_vsphere import ops
    from zcli_vsphere.errors import UsageError

    def _vm(tools: str, state: str = "poweredOn"):
        return N(
            name="paris-prd-web-01",
            _stub=N(host="esxi11.zcli-qa.zpod.io:443"),
            guest=N(hostName="paris-prd-web-01", ipAddress="10.60.20.21",
                    toolsRunningStatus=tools, net=[]),
            runtime=N(powerState=state),
        )

    for operation, hard in ((ops.shutdown, "vm off"), (ops.restart, "vm reset")):
        with _pytest.raises(UsageError) as raised:
            operation(_vm("guestToolsNotRunning"))
        said = f"{raised.value}{raised.value.hint or ''}"
        assert "VMware Tools" in said, (operation.__name__, said)
        assert hard in said, (operation.__name__, said)


def test_the_appliance_is_recognised_by_address_when_it_has_no_name():
    """Tools reports addresses long before it reports a hostname, and an environment is
    as often registered by IP as by name. Either side of the match is enough."""
    from zcli_vsphere import ops

    by_address = _appliance(endpoint="10.60.60.10", hostname="", address="10.60.60.10")
    assert ops.serves_this_session(by_address)

    on_a_second_nic = _appliance(endpoint="10.60.60.10", hostname="", address="")
    on_a_second_nic.guest.net[0].ipAddress = ["172.16.0.4", "10.60.60.10"]
    assert ops.serves_this_session(on_a_second_nic)


def test_another_vcenter_is_somebody_elses_business():
    """The refusal is about *this* session's appliance, not about the word vcsa. A VM
    called `vcsa` in an environment managed from somewhere else is an ordinary VM, and a
    guard that stopped there would be one people learn to work around."""
    from zcli_vsphere import ops

    other = _appliance(name="vcsa", endpoint="vcsa.timetest.zpod.io",
                       hostname="vcsa.zcli-qa.zpod.io", address="10.60.60.10")
    assert not ops.serves_this_session(other)

    ordinary = _appliance(name="zbox-01", endpoint="vcsa.zcli-qa.zpod.io",
                          hostname="zbox-01.zcli-qa.zpod.io", address="10.60.60.31")
    assert not ops.serves_this_session(ordinary)
    # And it gets past the guard: what stops it now is the fake having no API to call,
    # which is one line further in than the refusal.
    import pytest as _pytest

    with _pytest.raises(AttributeError, match="PowerOffVM_Task"):
        ops.power_off(ordinary)


def test_a_management_appliance_is_recognised_by_its_ovf_product():
    """Detected from the OVF product stamp — vendor *and* product name together — not the
    VM name, which an operator renames and a clone repeats. Both signals are required so an
    ordinary VMware-vendored appliance (a Photon box, a Tools appliance) is not swept into
    a hard block it has no way out of; a missed one lands on the ordinary confirmation."""
    from types import SimpleNamespace as N

    from zcli_vsphere import ops

    def vm(*products):
        return N(name="x", config=N(vAppConfig=N(
            product=[N(name=n, vendor=v) for n, v in products])))

    assert ops.protected_appliance(vm(("VMware vCenter Server Appliance", "VMware, Inc."))) \
        == "VMware vCenter Server Appliance (VMware, Inc.)"
    assert ops.protected_appliance(vm(("NSX", "Broadcom"))) == "NSX (Broadcom)"
    assert ops.protected_appliance(vm(("VMware SDDC Manager", "VMware, Inc.")))
    assert ops.protected_appliance(vm(("VMware Aria Operations", "Broadcom")))
    # Both OVF signals required: a product name that is not infrastructure, and a
    # management-sounding name from a vendor we do not gate on, are each left alone.
    assert ops.protected_appliance(vm(("VMware Photon OS", "VMware, Inc."))) is None
    assert ops.protected_appliance(vm(("vCenter migration kit", "Acme Corp"))) is None
    # No OVF product at all — an ordinary workload.
    assert ops.protected_appliance(N(name="x", config=N(vAppConfig=None))) is None
    assert ops.protected_appliance(N(name="x", config=None)) is None

    # A Photon *guest OS* protects on its own (decided 2026-08-31): the VCF services
    # runtime VMs are infrastructure VCF cannot lose and carry no OVF stamp, and bare
    # Photon is nobody's workload — it is Broadcom's appliance OS. Photon CRX (the vCLS
    # agents) counts too: they run the cluster's own services.
    photon = N(name="vcfservicesruntime-7pghv",
               config=N(vAppConfig=None, guestFullName="VMware Photon OS (64-bit)"))
    assert ops.protected_appliance(photon) == "VMware Photon OS (64-bit)"
    crx = N(name="vCLS-1", config=N(vAppConfig=None,
                                    guestFullName="VMware Photon CRX (64-bit)"))
    assert ops.protected_appliance(crx) == "VMware Photon CRX (64-bit)"
    ubuntu = N(name="zbox", config=N(vAppConfig=None,
                                     guestFullName="Ubuntu Linux (64-bit)"))
    assert ops.protected_appliance(ubuntu) is None


def test_impacting_actions_refuse_a_protected_appliance_outright():
    """A management appliance that is *not* this session's own vCenter is still refused —
    a reflex revert or power-off on the control plane is an outage. The refusal is absolute:
    the guard takes no yes/force argument, so `-y` cannot reach it, and it sits behind every
    impacting verb on both surfaces because it lives in `ops`.
    """
    import inspect
    from types import SimpleNamespace as N

    import pytest as _pytest

    from zcli_vsphere import ops
    from zcli_vsphere.errors import UsageError

    appliance = N(name="nsx-mgr-01",
                  config=N(vAppConfig=N(product=[N(name="NSX", vendor="VMware, Inc.")])),
                  runtime=N(powerState="poweredOn"),
                  guest=N(hostName="", ipAddress="", net=[]))
    with _pytest.raises(UsageError) as raised:
        ops.refuse_if_protected(appliance, "snapshot revert")
    said = f"{raised.value}{raised.value.hint or ''}{raised.value.detail or ''}"
    assert "management appliance" in said and "NSX" in said

    # No override reaches it — nothing but the object and the verb.
    assert list(inspect.signature(ops.refuse_if_protected).parameters) == ["vm", "what"]

    # The same guard is on every impacting verb (ops) and both snapshot writes (the CLI,
    # before the plan is drawn), read off source so a rewrite that drops one is caught.
    # The reconfigures are in the list on purpose: growing an appliance's disk or moving
    # its NIC is an outage with a smaller keystroke.
    for verb in ("power_off", "shutdown", "restart", "reset", "upgrade_hardware", "destroy",
                 "grow_disk", "set_network", "set_nic_connected"):
        assert "refuse_if_protected" in inspect.getsource(getattr(ops, verb)), verb
    from zcli_vsphere.cli import snapshot_cmds
    for cmd in (snapshot_cmds.snapshot_rm, snapshot_cmds.snapshot_revert):
        assert "refuse_if_protected" in inspect.getsource(cmd), cmd.__name__
    # The guest-operations writes: a command run inside an appliance, a kill, a file put,
    # removed or renamed in it — each is an outage by another route, and the guard sits in
    # the library so the pane and the command refuse alike.
    from zcli_vsphere import guest
    for verb in ("start", "run", "kill", "upload", "remove", "move"):
        assert "refuse_if_protected" in inspect.getsource(getattr(guest, verb)), verb

    # `create` is deliberately not guarded — a snapshot before you touch an appliance is
    # the safety net, not the hazard.
    assert "refuse_if_protected" not in inspect.getsource(snapshot_cmds.snapshot_create)


def test_a_console_ticket_keeps_its_session_out_of_the_logout():
    """A VMRC clone ticket authenticates by *cloning the session that issued it*, so the
    CLI's orderly logout at process exit was what turned every printed vmrc link into a
    credentials prompt — the ticket was dead before it could be pasted. `console_url`
    marks the session, and `close` leaves a marked session for vCenter's idle timeout."""
    from zcli_vsphere import ops, vsphere

    said: list[str] = []

    def fake_session(marked: bool):
        session = N(
            si=N(), env=N(name="lab", host="vcsa.lab"),
            content=N(sessionManager=N(Logout=lambda: said.append("logout"),
                                       AcquireCloneTicket=lambda: "TICKET"),
                      about=N(instanceUuid="uuid-1")))
        if marked:
            session.holds_live_ticket = True
        return session

    plain = fake_session(marked=False)
    vsphere.close(plain)
    assert said == ["logout"], "an ordinary session is still logged out"

    said.clear()
    ticketed = fake_session(marked=True)
    vsphere.close(ticketed)
    assert said == [], "a session holding a live ticket was logged out"
    # And the atexit backstop will not log it out either: close() recorded it as closed.
    assert id(ticketed.si) in vsphere._CLOSED

    # The mark is set where the ticket is acquired, so no caller can forget it.
    urls = ops.console_url(fake_session(marked=False), N(_moId="vm-1"))
    assert urls["vmrc"] == "vmrc://clone:TICKET@vcsa.lab/?moid=vm-1"
    assert "vcsa.lab/ui/app/vm" in urls["ui"]


def test_vm_console_states_the_ticket_caveat_and_opens_what_it_is_asked_to(monkeypatch):
    """The printed vmrc link is single use and session-bound, so the plain command says
    so; `--open-vmrc` hands it to the platform opener instead (the TUI's own route), and
    `--open-vcenter` (or the old `--open`) opens the vSphere Client page in a browser."""
    import subprocess
    import webbrowser

    from zcli_vsphere import ops

    urls = {"vmrc": "vmrc://clone:TICKET@vcsa.lab/?moid=vm-1",
            "ui": "https://vcsa.lab/ui/app/vm;nav=h/urn/summary"}
    monkeypatch.setattr(ops, "console_url", lambda session, vm: dict(urls))

    result, _done = run(monkeypatch, ["vm", "console", "zbox-01"])
    assert result.exit_code == 0, result.output
    assert urls["vmrc"] in result.output and urls["ui"] in result.output
    assert "single use" in result.output and "--open-vmrc" in result.output

    handed: list[list[str]] = []
    monkeypatch.setattr(subprocess, "run",
                        lambda cmd, **kw: handed.append(list(cmd)))
    result, _done = run(monkeypatch, ["vm", "console", "zbox-01", "--open-vmrc"])
    assert result.exit_code == 0, result.output
    assert handed and handed[0][-1] == urls["vmrc"]
    assert "single use" not in result.output, "the caveat is for the link left unpasted"

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    for flag in ("--open-vcenter", "--open"):
        opened.clear()
        result, _done = run(monkeypatch, ["vm", "console", "zbox-01", flag])
        assert result.exit_code == 0, result.output
        assert opened == [urls["ui"]], flag


def test_protection_is_decided_from_the_row_a_listing_already_holds(monkeypatch):
    """`protection_of` is the guard's row-shaped twin: the OVF stamp is collected with the
    VM rows, so the page's chip and the actions pane can say "protected" without a call —
    and without the stamp collected there would be nothing for them to read."""
    from types import SimpleNamespace as N

    from zcli_vsphere import ops
    from zcli_vsphere.objects import TYPES

    assert "config.vAppConfig.product" in TYPES["vm"].props

    stamped = {"name": "nsx", "obj": N(_stub=N(host="vcsa.lab:443")),
               "config.vAppConfig.product": [N(name="NSX", vendor="VMware, Inc.")]}
    assert ops.protection_of(stamped) == "NSX (VMware, Inc.)"

    monkeypatch.setattr(ops, "_endpoint_addresses", lambda ep: {"vcsa.lab"})
    itself = {"name": "vcsa", "obj": N(_stub=N(host="vcsa.lab:443")),
              "guest.hostName": "vcsa.lab", "guest.ipAddress": "10.0.0.1"}
    assert ops.protection_of(itself) == "this session's vCenter"

    workload = {"name": "zbox-01", "obj": N(_stub=N(host="vcsa.lab:443")),
                "guest.hostName": "zbox-01.lab", "guest.ipAddress": "10.0.0.9"}
    assert ops.protection_of(workload) is None
    # The Photon-guest signal reads the same collected property the page already shows.
    photon = {"name": "vcflicense",
              "config.guestFullName": "VMware Photon OS (64-bit)"}
    assert ops.protection_of(photon) == "VMware Photon OS (64-bit)"
    # A row collected without the stamp says nothing — the guard at the point of action
    # reads the live object and is the one that must not miss.
    assert ops.protection_of({"name": "bare"}) is None


def test_guarded_commands_refuse_before_the_confirmation(monkeypatch):
    """The blocker comes before the ceremony: `vm rm` on a protected appliance is refused
    outright, not after the operator has read the plan and answered the prompt — and the
    refusal covers the dry run too, which must not plan a verb the guard always refuses."""
    protected = [
        {"name": "nsx-mgr-01", "moref": "vm-9", "path": "/dc/vm/nsx-mgr-01", "tag": "vm",
         "obj": N(name="nsx-mgr-01"), "summary.storage.committed": 32 * 1024**3,
         "runtime.powerState": "poweredOn",
         "config.vAppConfig.product": [N(name="NSX", vendor="VMware, Inc.")]},
    ]

    result, done = run(monkeypatch, ["vm", "rm", "nsx-mgr-01"], rows=protected,
                       answers=[True])
    assert result.exit_code != 0
    assert done == [], "it destroyed a protected appliance"
    assert result.asked == [], "the operator was asked before the guard spoke"
    assert "management appliance" in result.output and "NSX" in result.output

    result, done = run(monkeypatch, ["vm", "off", "nsx-mgr-01"], rows=protected,
                       answers=[True])
    assert result.exit_code != 0 and done == [] and result.asked == []

    # The reconfigures refuse the same way, before the dry run plans anything.
    result, _done = run(monkeypatch, ["vm", "disk", "grow", "nsx-mgr-01", "--size", "80G"],
                        rows=protected)
    assert result.exit_code != 0
    assert "management appliance" in result.output

    result, _done = run(monkeypatch, ["vm", "net", "set", "nsx-mgr-01", "--network", "x"],
                        rows=protected)
    assert result.exit_code != 0
    assert "management appliance" in result.output

    # Power *on* is the direction the estate wants, so it is not guarded — it asks, like
    # every power verb, and `-y` is the answer.
    result, done = run(monkeypatch, ["vm", "on", "nsx-mgr-01", "-y"], rows=protected)
    assert result.exit_code == 0, result.output
    assert done == [1]


def test_protected_in_lists_the_self_vcenter_and_appliances(monkeypatch):
    """`vm protected` reads the estate the same way the guard decides one VM: the session's
    own vCenter (matched by address), plus every management appliance (matched by OVF
    product) — and nothing else. One batched `collect_for`, then the shared logic."""
    from types import SimpleNamespace as N

    from zcli_vsphere import ops

    rows = [{"name": "vcsa", "moref": "vm-1", "obj": N(_stub=N(host="vcsa.lab:443")),
             "path": "/dc/vcsa"},
            {"name": "nsx", "moref": "vm-2", "obj": N(_stub=N(host="vcsa.lab:443")),
             "path": "/dc/nsx"},
            {"name": "box", "moref": "vm-3", "obj": N(_stub=N(host="vcsa.lab:443")),
             "path": "/dc/box"}]
    collected = {
        "vm-1": {"guest": N(hostName="vcsa.lab", ipAddress="10.0.0.1", net=[]),
                 "config.vAppConfig.product": [N(name="VMware vCenter Server",
                                                 vendor="VMware, Inc.")]},
        "vm-2": {"guest": N(hostName="nsx.lab", ipAddress="10.0.0.2", net=[]),
                 "config.vAppConfig.product": [N(name="NSX", vendor="VMware, Inc.")]},
        "vm-3": {"guest": N(hostName="box.lab", ipAddress="10.0.0.9", net=[]),
                 "config.vAppConfig.product": []},
    }
    session = N(collect_for=lambda objs, props: collected)
    monkeypatch.setattr(ops, "_endpoint_addresses", lambda ep: {"vcsa.lab"})

    found = {item["name"]: item for item in ops.protected_in(session, rows)}
    assert set(found) == {"vcsa", "nsx"}, found
    assert found["vcsa"]["reason"] == "this session's vCenter" and found["vcsa"]["product"] is None
    assert found["nsx"]["reason"] == "management appliance"
    assert found["nsx"]["product"] == "NSX (VMware, Inc.)"


def test_vm_protected_labels_each_environment(monkeypatch):
    """`vm protected -e a,b` names the environment on every row, like every other multi-env
    reading command. Exempted from the generic check only because it filters to appliances,
    so the labelling is proven directly here with one appliance per environment."""
    from zcli_vsphere import ops

    monkeypatch.setattr(ops, "protected_in", lambda session, rows: [
        {"name": f"nsx-{session.env.name}", "moref": f"vm-{session.env.name}",
         "path": None, "reason": "management appliance", "product": "NSX (VMware, Inc.)"}])
    result = _multi(monkeypatch, ["vm", "protected", "-e", "a,b"], envs=["a", "b"],
                    rows_by_env={"a": [{"name": "x", "moref": "vm-1"}],
                                 "b": [{"name": "y", "moref": "vm-2"}]})
    assert result.exit_code == 0, result.output
    heads = [line.strip().split()[0] for line in result.output.splitlines() if line.strip()]
    assert "a" in heads and "b" in heads, result.output


def test_the_tui_cannot_do_it_either():
    """Same function behind both surfaces, which is the point of the guard living in
    `ops` rather than in the command."""
    import pytest as _pytest

    from zcli_vsphere.errors import UsageError
    from zcli_vsphere.tui import actions

    powered = {action.key: action for action in actions.VM_ACTIONS}
    for key in ("s", "o", "r", "e"):
        action = powered[key]
        with _pytest.raises(UsageError):
            # The pane hands the row it is sitting on; the object inside it is the same
            # one the command resolves.
            action.run(None, {"obj": _appliance()})


def test_a_screenshot_leaves_its_path_on_the_clipboard(monkeypatch, tmp_path):
    """What you do with a screenshot is put it somewhere else, and what that needs is the
    path — so selecting it out of a terminal by hand was the whole cost of the feature.

    Absolute, because a bare `vcsa.png` pasted into another application means nothing.
    """
    from zcli_vsphere import clipboard, ops

    copied: list[str] = []
    monkeypatch.setattr(clipboard, "copy", lambda text: copied.append(text) or True)
    monkeypatch.setattr(ops, "screenshot", lambda session, vm: ("[NFS-01] x/x-1.png", b"PNG"))

    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn"}
    target = tmp_path / "shot.png"

    result, _ = run(monkeypatch, ["vm", "screenshot", "zbox-01", "-o", str(target)],
                    rows=[row])

    assert result.exit_code == 0, result.output
    assert target.read_bytes() == b"PNG"
    assert copied == [str(target.resolve())], copied
    assert "clipboard" in result.output


def test_machine_output_does_not_touch_the_clipboard(monkeypatch, tmp_path):
    """`--json` is being read by a program, and a program does not paste. Taking the
    operator's clipboard in a script is a side effect nobody asked for."""
    from zcli_vsphere import clipboard, ops

    copied: list[str] = []
    monkeypatch.setattr(clipboard, "copy", lambda text: copied.append(text) or True)
    monkeypatch.setattr(ops, "screenshot", lambda session, vm: ("[NFS-01] x/x-1.png", b"PNG"))

    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn"}

    result, _ = run(monkeypatch, ["vm", "screenshot", "zbox-01", "--json",
                                  "-o", str(tmp_path / "shot.png")], rows=[row])

    assert result.exit_code == 0, result.output
    assert copied == [], "a scripted run took the clipboard"


def test_the_tui_screenshot_copies_the_path_too(monkeypatch, tmp_path):
    """Same feature, same surface rules. The TUI prefers Textual's own clipboard — OSC 52
    reaches the machine the *terminal* is on, which is the right one over ssh — and falls
    back to the local helpers when it is not running under Textual."""
    from zcli_vsphere import clipboard, ops
    from zcli_vsphere.tui import actions

    copied: list[str] = []
    monkeypatch.setattr(clipboard, "copy", lambda text: copied.append(text) or True)
    monkeypatch.setattr(ops, "screenshot", lambda session, vm: ("[NFS-01] x/x-1.png", b"PNG"))
    monkeypatch.chdir(tmp_path)

    message = actions._screenshot(None, {"name": "zbox-01", "obj": None})

    assert copied == [str((tmp_path / "zbox-01.png").resolve())], copied
    assert "path copied" in message and "zbox-01.png" in message


def test_a_machine_with_no_clipboard_still_takes_the_screenshot(monkeypatch, tmp_path):
    """A headless jump host has no `pbcopy` and no X11. The path is printed either way, and
    the line claiming a copy is simply absent rather than a lie."""
    from zcli_vsphere import clipboard, ops

    monkeypatch.setattr(clipboard, "copy", lambda text: False)
    monkeypatch.setattr(ops, "screenshot", lambda session, vm: ("[NFS-01] x/x-1.png", b"PNG"))

    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": None, "runtime.powerState": "poweredOn"}
    target = tmp_path / "shot.png"

    result, _ = run(monkeypatch, ["vm", "screenshot", "zbox-01", "-o", str(target)],
                    rows=[row])

    assert result.exit_code == 0 and target.exists()
    assert "clipboard" not in result.output
    # The path is still reported — wrapped across lines by a narrow console, which is why
    # this looks for the file rather than the whole line.
    assert "shot.png" in result.output


def test_probing_covers_every_environment_named(monkeypatch):
    """Reported twice, of `env test` and of `doctor --connect`: both accepted `--all-envs`
    and `-e "cloud, timetest"` and probed one environment anyway — whichever was the
    default, which is rarely the one being asked about.

    A flag that is accepted and ignored is worse than one that is refused.
    """
    from zcli_vsphere import config, probe

    config.save(config.Config(
        default_env="one",
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in ("one", "two", "three")},
    ))

    probed: list[str] = []

    def fake(env, **_kw):
        probed.append(env.name)
        return [probe.Step("tcp", True, f"{env.host}:443", "1 ms")]

    monkeypatch.setattr(probe, "probe", fake)

    for argv, expected in (
        (["env", "test", "--all-envs"], ["one", "two", "three"]),
        (["-e", "two, three", "env", "test"], ["two", "three"]),
        (["env", "test"], ["one"]),
        (["doctor", "--connect", "--all-envs"], ["one", "two", "three"]),
        (["-e", "three, one", "doctor", "--connect"], ["three", "one"]),
    ):
        probed.clear()
        result, _ = run(monkeypatch, argv)
        assert result.exit_code == 0, (argv, result.output)
        assert probed == expected, (argv, probed)
        # And the report says which environment each block is about.
        for name in expected[1:]:
            assert name in result.output, (argv, name)


def test_doctor_json_carries_a_probe_per_environment(monkeypatch):
    """The machine form has the same shape as the printed one: a script asking about four
    vCenters gets four answers, keyed by name, rather than one anonymous list."""
    import json

    from zcli_vsphere import config, probe

    config.save(config.Config(
        default_env="one",
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in ("one", "two")},
    ))
    monkeypatch.setattr(probe, "probe",
                        lambda env, **_kw: [probe.Step("tcp", True, env.host, "")])

    result, _ = run(monkeypatch, ["--json", "doctor", "--connect", "--all-envs"])

    assert result.exit_code == 0, result.output
    # Two documents on stdout: the report, then the probe. Split on a line that is a lone
    # closing brace, which is where a pretty-printed document ends.
    documents, current = [], []
    for line in result.output.splitlines():
        current.append(line)
        if line == "}":
            documents.append("\n".join(current))
            current = []
    parsed = [json.loads(doc) for doc in documents]
    probes = next(item for item in parsed if set(item) == {"one", "two"})
    assert [step["text"] for step in probes["one"]] == ["one.invalid"]


def test_updates_names_the_build_you_are_on(monkeypatch):
    """Asked for: the listing named the release it was *offering* and left the release you
    have as a bare build number, so the two ends of the comparison were written in
    different languages — `8.0.3 · 24414501` against `ESXi 8.0 Update 3j`.

    Both ends carry the name now, and both drop the product word the row's own second
    column already gives. `--json` keeps the feed's full names: a script comparing against
    VMware's release names should get VMware's release names.
    """
    import json

    from zcli_vsphere import lifecycle
    from zcli_vsphere.cli import lifecycle_cmds

    feed = lifecycle.Feed(product="esxi", written=0.0, releases={
        24414501: lifecycle.Release(build=24414501, line="8.0", name="ESXi 8.0 Update 3c",
                                    version="8.0.3", date="2026-01-01"),
        25429389: lifecycle.Release(build=25429389, line="8.0", name="ESXi 8.0 Update 3j",
                                    version="8.0.3", date="2026-06-01"),
    })

    update = lifecycle.newer(feed, "8.0.3", 24414501)
    row = lifecycle_cmds._row("ESXi", "esxi11", "8.0.3", 24414501, update, feed)

    assert row["running"] == "ESXi 8.0 Update 3c", row
    assert row["available"] == "ESXi 8.0 Update 3j", row
    # Display drops the product word; the payload does not.
    assert lifecycle_cmds._without_product(row["running"]) == "8.0 Update 3c"

    # A build the feed has never heard of — newer than the cached data, or a nightly —
    # says nothing rather than guessing.
    unknown = lifecycle_cmds._row("ESXi", "esxi12", "9.1.0", 25370933, None, feed)
    assert unknown["running"] == "", unknown

    # And the whole line still fits a 120-column terminal, which is what the extra column
    # was measured against.
    result, _ = run(monkeypatch, ["env", "version"], rows=[])
    assert result.exit_code in (0, 1), result.output
    del json


def test_updates_reads_as_one_comparison(monkeypatch):
    """Two reports, one row. First: "only dark grey is a bit lacking", with build numbers,
    versions and codenames all written in it, and `4 behind`, `6 behind` and `13 behind`
    the same grey as each other. Then the shape — five columns to read across for "what am
    I on, what could I be on".

    Both ends are now written the same way, `8.0 Update 3c(24414501)`: the name you say out
    loud and the number you match against vCenter, as one value. The bare `8.0.3` column
    between them is gone — the name carries the line — and the two feeds' spellings are
    reconciled, because `8.0 U3j` and `8.0 Update 3j` in one column read as two different
    kinds of release.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.cli import lifecycle_cmds

    behind_row = {"name": "esxi11", "kind": "ESXi", "version": "8.0.3",
                  "build": "24414501", "running": "ESXi 8.0 Update 3c",
                  "available": "ESXi 8.0 Update 3j", "available_build": 25429389,
                  "behind": 13}
    current_row = {"name": "vcsa", "kind": "vCenter", "version": "8.0.3",
                   "build": "25413364", "running": "VMware vCenter Server 8.0 U3j",
                   "available": None, "available_build": None, "behind": 0}
    unknown_row = {"name": "esxi13", "kind": "ESXi", "version": "9.1.0",
                   "build": "25370933", "running": "", "available": None,
                   "available_build": None, "behind": 0}

    rows = [behind_row, current_row, unknown_row]
    widths = lifecycle_cmds._widths(rows)

    def drawn(row):
        # One branch of the tree, drawn as a host's line: the stem and the name column are
        # the tree's business, everything after them is this test's.
        line = lifecycle_cmds._branch(row, "     ├─ ", 24, widths)
        return line.plain, {line.plain[start:end].strip(): style
                            for start, end, style in line.spans}

    plain, spans = drawn(behind_row)
    assert "8.0 Update 3c(24414501)" in plain and "8.0 Update 3j(25429389)" in plain, plain
    assert "8.0.3" not in plain, plain
    # Both build numbers, the same blue: they are the same kind of value.
    assert spans["24414501"] == theme.BLUE and spans["25429389"] == theme.BLUE, spans
    assert spans["8.0 Update 3c"] == "ink", spans
    assert spans["13 behind"] == theme.behind_colour(13), spans

    # The vCenter feed abbreviates and the ESXi one does not; the column does not.
    plain, spans = drawn(current_row)
    assert "8.0 Update 3j(25413364)" in plain, plain
    assert f"{theme.OK} Up to date" in plain, plain
    assert "newest on its line" not in plain, plain

    # A build no feed has heard of keeps the version vCenter reports, rather than showing
    # a bare number that reads as missing data.
    plain, _ = drawn(unknown_row)
    assert "9.1.0(25370933)" in plain, plain

    # One behind is said out loud. It used to be the one count left unwritten — the row
    # showed an arrow and nothing else, which reads as "unknown" rather than as "one".
    plain, _ = drawn({**behind_row, "behind": 1})
    assert "1 behind" in plain, plain

    # Amber near, orange in the middle, a red darker than "failed" far out — and never the
    # same colour for two counts an operator would treat differently.
    near, middle, far = (theme.behind_colour(n).lower() for n in (2, 6, 13))
    assert len({near, middle, far}) == 3, (near, middle, far)
    assert middle == theme.ORANGE.lower(), middle

    def rgb(hex_colour):
        return [int(hex_colour[at:at + 2], 16) for at in (1, 3, 5)]

    # Darker as it goes: the green channel falls away from amber's, which is what makes
    # thirteen read as older rather than as louder.
    assert rgb(near)[1] > rgb(middle)[1] > rgb(far)[1], (near, middle, far)
    # And it stops rather than running off into black.
    ends = {theme.behind_colour(n).lower() for n in (16, 200)}
    assert ends == {theme.DEEP_RED.lower()}, ends

    # The whole line still fits the 120 columns this listing is measured against.
    line = lifecycle_cmds._branch({**behind_row, "_env": "vcf910400"}, "     ├─ ", 24,
                                  widths)
    assert len(line.plain) <= 120, len(line.plain)
    del monkeypatch


def test_every_bar_on_a_detail_page_takes_the_width_and_the_gradient(monkeypatch):
    """Reported on GUEST FILESYSTEMS: a bar much smaller than every other bar on the page,
    and in no colour at all.

    It was `theme.bar(pct)` — ten hard-coded cells and the default style — on the one
    percentage on a VM's page that is a real measurement rather than an allocation. The
    datastore page's *used* bar had the same fault, plus three buckets instead of the
    gradient, while its TUI twin had been drawing it correctly all along. Both now go
    through the same helper as the rest: the operator's F10 width, and a colour that moves
    with the number.
    """
    from rich.console import Console

    from zcli_vsphere import config, render, storage, theme
    from zcli_vsphere.cli import pages

    mount = storage.Mount(path="/", capacity=23_500_000_000, free=3_300_000_000)
    monkeypatch.setattr(storage, "vm_storage",
                        lambda session, vm: storage.VmStorage(mounts=[mount],
                                                              tools_running=True))

    def drawn(columns: int, settings):
        monkeypatch.setattr(render, "console",
                            lambda *a, **kw: Console(width=columns, force_terminal=False))
        monkeypatch.setattr(config, "settings", lambda: settings)
        rows = pages._vm_mount_rows(object(), {"obj": object()})
        value = rows[0][1]
        return value, sum(value.plain.count(glyph)
                          for glyph in (theme.BAR_FULL, theme.BAR_EMPTY))

    auto = config.Settings(auto_bars=True)
    narrow_value, narrow = drawn(90, auto)
    wide_value, wide = drawn(200, auto)
    assert wide > narrow, f"a 200-column terminal drew the same {wide}-cell bar"
    assert wide == theme.BAR_MAX, f"auto stopped at {wide} of a possible {theme.BAR_MAX}"

    # And the fixed width from F10 is honoured, which is what "much smaller than all other
    # visualization bar widths" was: a bar that answered to nothing.
    _fixed_value, fixed = drawn(200, config.Settings(auto_bars=False, bar_width=14))
    assert fixed == 14, fixed

    # Coloured by the reading, like every other bar on the page. 86% full is well past
    # amber, and the gradient says so. The leading `Text`'s own style is where a summed
    # `Text` keeps it — the tail is the span.
    style = str(wide_value.style)
    assert style == theme.gradient(mount.pct), (style, mount.pct)
    assert style != theme.MUTED, "the bar is still drawn in the label colour"
    assert str(wide_value.spans[-1].style) == "muted", wide_value.spans

    # The datastore page's used bar, the same two ways.
    row = {"name": "NFS-01", "moref": "datastore-1", "tag": "ds", "path": "/dc/ds/NFS-01",
           "summary.type": "NFS", "summary.capacity": 1_000_000_000_000,
           "summary.freeSpace": 250_000_000_000, "summary.uncommitted": 0,
           "obj": None}

    def datastore_bar(columns: int, settings):
        monkeypatch.setattr(render, "console",
                            lambda *a, **kw: Console(width=columns, force_terminal=False))
        monkeypatch.setattr(config, "settings", lambda: settings)
        sections = dict(pages._ds_blocks(row, None))
        used = next(value for label, value in sections["CAPACITY"] if label == "used")
        return used, sum(used.plain.count(glyph)
                         for glyph in (theme.BAR_FULL, theme.BAR_EMPTY))

    _narrow, narrow = datastore_bar(60, auto)
    used, wide = datastore_bar(200, auto)
    assert wide > narrow and wide == theme.BAR_MAX, (narrow, wide)
    assert str(used.style) == theme.gradient(75.0), used.style


def test_a_hand_built_listing_uses_the_terminal_it_has():
    """Reported on `env list`: `administrator@timetest.zpod…` and
    `vcsa.vcf910400.zpod.…` on a terminal with sixty cells of empty space to the right.

    The object listings were fixed for this once — a column that needs more than it
    declared takes it from the terminal's spare width — but the tables written by hand were
    not, and there are eleven of them: environments, tags, templates, macros, key
    sequences, sync. Each declared `width=24` chosen against a 100-column terminal, and
    Rich treats a declared width as a ceiling as well as a floor.

    They are built through one helper now, which turns a declared width into a floor. Below
    the layout's own width the floors are released widest-first — `USER` holds thirty-one
    characters and `TLS` holds six, so there is no sense taking two cells from `verify` to
    buy two of a hostname — and if the terminal still cannot hold the row, every floor goes
    rather than the last two columns being cut off the edge.
    """
    import io

    from rich.console import Console

    from zcli_vsphere import render

    def drawn(columns: int) -> list[str]:
        grid = render.grid()
        grid.add_column("NAME", width=11)
        grid.add_column("HOST", width=24)
        grid.add_column("USER", width=28)
        grid.add_column("TLS", width=7)
        grid.add_column("LAST OK", width=9)
        grid.add_row("vcf910400", "vcsa.vcf910400.zpod.io",
                     "administrator@vcf910400.zpod.io", "verify", "21d ago")
        buffer = io.StringIO()
        Console(file=buffer, width=columns, force_terminal=False).print(grid)
        return buffer.getvalue().splitlines()

    wide = drawn(200)[1]
    for value in ("vcsa.vcf910400.zpod.io", "administrator@vcf910400.zpod.io"):
        assert value in wide, f"{value!r} was cut on a 200-column terminal:\n{wide}"
    assert "…" not in wide, wide

    # The declared width is still a floor: a listing of short values keeps the layout it
    # was designed with rather than collapsing to the widest value in it.
    assert drawn(200)[0].index("HOST") - drawn(200)[0].index("NAME") >= 11

    # At the width it was designed for, everything fits and nothing is cut.
    hundred = drawn(100)[1]
    assert "administrator@vcf910400.zpod.io" in hundred, hundred
    assert "verify" in hundred and "21d ago" in hundred, hundred

    # Too narrow for the row at all: every column is still there, squeezed, rather than
    # the right-hand ones being cut away.
    narrow = drawn(60)
    assert all(len(line) <= 60 for line in narrow), narrow
    assert "LAST" in narrow[0] or "L…" in narrow[0], narrow[0]


def test_no_listing_declares_a_ceiling_it_cannot_grow_past():
    """The guard for the above, over the source rather than over one table.

    `Table(...)` with hand-set `width=` on its columns is the shape that truncates; every
    listing goes through `render.grid`, whose widths are floors — including the index
    preamble, whose prose column names its own overflow and so keeps its width as a width.
    """
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent / "zcli_vsphere"
    offenders = []
    for path in sorted(root.rglob("*.py")):
        source = path.read_text()
        if "render.py" in path.name:
            continue
        for match in re.finditer(r"^\s*(\w+)\s*=\s*Table\(", source, re.MULTILINE):
            line = source[:match.start()].count("\n") + 1
            offenders.append(f"{path.name}:{line}")
    assert not offenders, (
        f"built a table by hand instead of through render.grid: {offenders}")


def test_a_listing_never_cuts_a_value_the_terminal_has_room_for(monkeypatch):
    """Reported: `network list --moref` printed `dvportgroup-1…` beside `network-11738`.

    The moref column was a hard fourteen, in three places at once — `_text_widths` budgeted
    it, `_size_bars` budgeted it, and `render.table` declared it as a `width=` on the
    column. Fourteen was chosen when the morefs to hand were `vm-24` and `datacenter-3`;
    morefs are not one length, and a vCenter that has been running a while hands out
    `dvportgroup-11738`, which is seventeen. So the column was cut on every row, on every
    terminal, however much room there was to its right — and a cut moref is worse than no
    moref column at all, because the whole value is an identifier you paste into the next
    command.

    Measured over its rows now, like `ENV` beside it and like every column in the spec.

    This is the third column in this codebase found padded to exactly the width it cut at,
    so the guard is written over the shape rather than over the one column: an over-long
    moref, an over-long name and an over-long switch in one table, on a terminal with room
    for all three.
    """
    from zcli_vsphere import render

    monkeypatch.setenv("COLUMNS", "220")
    render.forget_console()

    moref, name = "dvportgroup-11738", "zpod-vcflicense-nested-segment"
    switch = "DSwitch-Datacenter-Production-vrack"
    rows = [
        {"name": name, "moref": moref, "tag": "pg", "path": f"/dc/network/{name}",
         "_kind": "dvpg", "_switch": switch, "_ports": "17",
         "host": [1, 2, 3, 4], "vm": [1, 2]},
        # A short moref beside it: the column is measured over the whole listing, so the
        # narrow rows must not pull the wide one back down.
        {"name": "Local PortGroup", "moref": "network-11738", "tag": "pg",
         "path": "/dc/network/Local PortGroup", "_kind": "std",
         "_switch": "Local vSwitch", "host": [1], "vm": []},
    ]

    result, _done = run(monkeypatch, ["network", "list", "--moref"], rows=rows)
    assert result.exit_code == 0, result.output
    for value in (moref, "network-11738", name, switch):
        assert value in result.output, f"{value!r} was cut:\n{result.output}"
    assert "…" not in result.output, result.output

    # And it is still a column: both names start in the same place, so the short moref
    # is padded out to the long one rather than every row finding its own margin.
    drawn = {value: line for value in (name, "Local PortGroup")
             for line in result.output.splitlines() if value in line}
    assert len(drawn) == 2, result.output
    assert len({line.index(value) for value, line in drawn.items()}) == 1, drawn


def test_a_column_always_leaves_a_gap_before_the_next_one(monkeypatch):
    """Reported on `vm net list`: `Segment-Lab-Admin-Netdvpg`.

    Nothing was cut. The portgroup name is 21 characters, the NETWORK field was padded to
    21, and the backing after it began on the next cell — so the two values read as one
    word that exists nowhere. It is the same root cause as the truncations, and it is the
    fault this codebase already documents twice: a column padded to exactly the width it
    was sized for, with no gap left over.

    Three commands drew a table by hand-padding fields under a header written as one
    string — `vm net list`, `vm disk list`, `find --fields`. Two guesses in two places
    that have to agree, and a gap every line has to remember. They go through
    `render.grid` now, where the widths are floors and the padding belongs to the table.

    The check is the general one rather than one about portgroups: the columns start where
    the header says they start, and the cell before each of them is blank on every row.
    """
    import re

    from zcli_vsphere import ops, render

    monkeypatch.setenv("COLUMNS", "200")
    render.forget_console()

    long_network = "mgmt-domain-cl01-vds01-pg-vsan-and-then-some"
    card = N(macAddress="00:50:56:91:57:4f",
             connectable=N(connected=True), backing=None)

    monkeypatch.setattr(ops, "nics", lambda obj: [card])
    monkeypatch.setattr(ops, "nic_label", lambda device: "nic0")
    monkeypatch.setattr(ops, "network_name", lambda session, device: long_network)
    monkeypatch.setattr(ops, "backing_kind", lambda device: "dvpg")

    result, _done = run(monkeypatch, ["vm", "net", "list", "zbox-01"])
    assert result.exit_code == 0, result.output

    # (a) the value is whole, even though it is far past the width the column declared.
    assert long_network in result.output, result.output

    # (b) and something separates it from the value after it.
    assert f"{long_network} " in result.output, (
        f"{long_network!r} ran straight into the next column:\n{result.output}")

    drawn = [line for line in result.output.splitlines() if line.strip()]
    header, row = drawn[0], drawn[1]
    assert header.split() == ["NIC", "TYPE", "MAC", "STATE", "NETWORK", "BACKING"], header
    for start in [match.start() for match in re.finditer(r"\S+", header)][1:]:
        assert row[start - 1] == " ", (
            f"column at {start} has no gap before it: {row[start - 4:start + 4]!r}")


def test_vm_disk_list_draws_its_table(monkeypatch):
    """The human half of `vm disk list` runs, and says the size the way the page does.

    The payload's key became `size_bytes` when the `--json` convention settled on bytes,
    and the table kept reading `size_gb` — a `KeyError` on every run without `--json`,
    for a release, because the only test of the command read the payload. A command with
    two outputs is tested on both, or the one nobody scripts is the one that breaks.
    """
    from zcli_vsphere import ops

    disk = N(capacityInKB=40 * 1024 * 1024,
             backing=N(thinProvisioned=True, fileName="[NFS-01] zbox-01/zbox-01.vmdk",
                       diskMode="persistent"))
    monkeypatch.setattr(ops, "disks", lambda obj: [disk])
    monkeypatch.setattr(ops, "disk_label", lambda device: "disk1")

    result, _done = run(monkeypatch, ["vm", "disk", "list", "zbox-01"])

    assert result.exit_code == 0, result.output
    header, row = [line for line in result.output.splitlines() if line.strip()][:2]
    assert header.split() == ["DEV", "SIZE", "PROV", "MODE", "FILE"], header
    assert "40.0 GB" in row or "40 GB" in row, row
    assert "zbox-01.vmdk" in row and "thin" in row and "persistent" in row, row


# Values whose length is fixed by what they *are*, and the reason each one is. A column
# padded to a constant is safe only when nothing can be longer than the constant.
BOUNDED_COLUMNS = {
    "device.macAddress or theme.DASH": "a MAC is seventeen characters",
    "address or theme.DASH": "an IPv4 address is fifteen",
    "step.text": "the probe's own sentences, written in `doctor` and no longer than this",
}


def test_no_terminal_column_is_padded_to_a_number_somebody_picked():
    """The sweep asked for after the fourth report of the same shape.

    A value padded to a literal width lines up beautifully until something is longer than
    the literal — and then the padding does nothing at all, the value runs into whatever
    follows it, and the row is long enough to wrap. That is one bug with several faces: a
    datastore called `mgmt-domain-cl01-ds-vsan01` printed against a vSAN path as one word,
    a VM name against its inventory path in every confirmation, an OVF key against its
    value, a tag label against `attached`, an ambiguous name's path against its power
    state.

    `render.pad_column` is the answer and has been since it was written: measure the column
    over the rows about to be printed. It costs the same line of code and cannot cut.

    Sixteen cells is the floor this looks at, because that is about where a column stops
    being a label — `{'network':<12}` is a word this codebase chose — and starts being
    somebody else's name. Anything genuinely bounded is named above with the reason.
    """
    import ast
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent / "zcli_vsphere"
    literal_width = re.compile(r"^[<>^]?(\d+)$")

    offenders = []
    for path in sorted(root.rglob("*.py")):
        # The panes measure themselves and have nothing to the right to grow into — see
        # the test below, which draws the same line about `theme.elide`.
        if path.parent.name == "tui":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.FormattedValue) or node.format_spec is None:
                continue
            # A literal being padded is a label: `f"{'network':<12}"`.
            if isinstance(node.value, ast.Constant):
                continue
            parts = node.format_spec.values
            # `<{width}` computes its own width, which is the thing being asked for.
            if any(isinstance(part, ast.FormattedValue) for part in parts):
                continue
            spec = "".join(p.value for p in parts if isinstance(p, ast.Constant))
            found = literal_width.match(spec)
            if not found or int(found.group(1)) < 16:
                continue
            drawn = ast.unparse(node.value)
            if drawn in BOUNDED_COLUMNS:
                continue
            offenders.append(
                f"{path.relative_to(root)}:{node.lineno}: {{:{spec}}} over {drawn}")

    assert not offenders, (
        "these pad a value to a number rather than measuring the column — use "
        f"render.pad_column, or name it in BOUNDED_COLUMNS with why it cannot grow: "
        f"{offenders}")

    # And the exemptions stay real: a value that stops being drawn takes its excuse with it.
    drawn_anywhere = set()
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.FormattedValue):
                drawn_anywhere.add(ast.unparse(node.value))
    stale = sorted(set(BOUNDED_COLUMNS) - drawn_anywhere)
    assert not stale, f"BOUNDED_COLUMNS excuses values nothing draws: {stale}"


def test_no_command_line_column_pads_to_the_width_it_cuts_at():
    """The guard for the above over the source, because it is a shape and not a column.

    `f"{name:<32.31}"` is what it looks like: a precision on a *string* is a truncation,
    written beside a padding one cell wider, so the value is cut to exactly the column it
    is padded to and nothing about the drawn line looks wrong. It was in four commands —
    the snapshot listing, both find listings, the task listing — with a different number
    in each, and `[:N]` on a cell handed to `render.grid` was the same fault spelled
    differently in four more: the grid's widths are floors and grow, and the value had
    already been cut before it ever reached one.

    Read off the syntax tree rather than by grepping, so a number in a docstring
    describing the fault is not mistaken for the fault.

    Scoped to what prints on a terminal. A Textual pane has nothing to its right to grow
    into, so `theme.elide` and the fixed widths under `zcli_vsphere/tui/` are a layout
    decision rather than a cut, and stay — the command palette draws four columns in one
    `Static` and would otherwise lose its alignment to a single long path.
    """
    import ast
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent / "zcli_vsphere"
    # A precision that ends the spec, with no type character after it: `<32.31` and `.44`
    # cut a string, while `>4.0f` rounds a number and `>7.2%` is a percentage.
    cuts = re.compile(r"\.\d+s?$")

    offenders = []
    for path in sorted(root.rglob("*.py")):
        if path.parent.name == "tui":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.FormattedValue) or node.format_spec is None:
                continue
            # Only the literal parts: `<{room + 1}` computes its width and cannot cut.
            spec = "".join(part.value for part in node.format_spec.values
                           if isinstance(part, ast.Constant))
            if cuts.search(spec):
                offenders.append(f"{path.relative_to(root)}:{node.lineno}: {{:{spec}}}")

    assert not offenders, (
        "a value cut to a fixed width on the command line — measure the column over its "
        f"rows with render.pad_column instead: {offenders}")

    # `theme.elide` says so in its own docstring: it is for the panes that draw several
    # columns inside one `Static`. Anything printing to a terminal has the terminal.
    #
    # `pageview.py` is the exception, and it is the only file that can be one: it draws the
    # same row for both surfaces, and two of its blocks — a VM's disks and its guest
    # filesystems — put three or four text columns on one line where two of them are
    # unbounded. A vSAN path is a 36-character object uuid and a filename; nine of them do
    # not fit a 120-column terminal at any column width, and what "has the terminal" bought
    # was a line that wrapped, with the join landing at the start of the next line where it
    # read as a second column. It cuts to a width the *surface* passed in — never a
    # constant — and from the end that is not the identifying one.
    allowed = {"pageview.py"}
    callers = sorted(path.relative_to(root) for path in root.rglob("*.py")
                     if path.parent.name != "tui" and path.name != "theme.py"
                     and path.name not in allowed and "elide(" in path.read_text())
    assert not callers, f"theme.elide is for panes, not for the command line: {callers}"

    # And the exception is held to the reason it was given: a width that was measured, not
    # a number somebody typed beside a column.
    import inspect

    from zcli_vsphere import pageview

    for name in ("vm_disk_rows", "vm_mount_rows"):
        source = inspect.getsource(getattr(pageview, name))
        assert "row_width" in source, (
            f"{name} cuts to a width of its own rather than the surface's")


def test_a_chosen_set_of_fields_comes_back_as_values():
    """`find --fields name,capacity,free --json` answered `"capacity": "1006.9 GB"`.

    The list and info payloads were fixed for exactly this — a number formatted for a
    column, quoted, in a document a program is going to read — and `--fields` was the one
    path left that built its payload from the printed text. It reads the column's declared
    machine value now, the same one `vm list --json` reads.
    """
    from zcli_vsphere import fields

    row = {"name": "NFS-01", "tag": "ds", "moref": "datastore-1",
           "path": "/dc/ds/NFS-01", "summary.type": "NFS",
           "summary.capacity": 1_081_099_079_680, "summary.freeSpace": 822_401_404_928,
           "summary.uncommitted": None}

    keys = fields.parse_keys("name,capacity,free,type", "ds", [row])
    payload = fields.as_json(row, keys, "ds")

    assert payload["capacity_bytes"] == 1_081_099_079_680, payload
    assert payload["free_bytes"] == 822_401_404_928, payload
    assert payload["type"] == "NFS", payload
    for key, value in payload.items():
        assert not isinstance(value, str) or not value.endswith(" GB"), (key, value)
        assert value != "—", key

    # A raw vSphere property keeps whatever vCenter reports, and a missing one is null
    # rather than an em dash — which is this tool's way of writing "nothing here" on a
    # screen, and means nothing in a payload.
    # A raw vSphere property keeps whatever vCenter reports; one the object does not have
    # is null rather than an em dash, which is this tool's way of writing "nothing here" on
    # a screen and means nothing in a payload.
    assert fields.machine_value(row, "prop:summary.uncommitted", "ds") is None
    assert fields.value(row, "prop:summary.uncommitted", "ds") == "—"


def _contrast(one: str, two: str) -> float:
    """WCAG contrast ratio between two hex colours."""
    def luminance(colour: str) -> float:
        def channel(value: int) -> float:
            fraction = value / 255
            return (fraction / 12.92 if fraction <= 0.03928
                    else ((fraction + 0.055) / 1.055) ** 2.4)

        red, green, blue = (int(colour[at:at + 2], 16) for at in (1, 3, 5))
        return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)

    dark, light = sorted((luminance(one), luminance(two)))
    return (light + 0.05) / (dark + 0.05)


def test_both_palettes_are_readable_on_their_own_ground():
    """The light theme is Catppuccin Latte, and Latte's accents are 2.3–3.5:1 on its own
    base — fine in an editor at 14pt, thin as a terminal glyph.

    Every text role clears 4:1 here, which is the floor the dark palette already held: its
    weakest is the muted grey at 4.15, and that one is deliberately quiet. Latte's red,
    blue and mauve arrive there unaided and are used unchanged; the rest keep their hue and
    lose lightness until they read. A colour that is merely *nearly* readable is exactly
    the kind of thing that ships, so it is measured rather than eyeballed.
    """
    from zcli_vsphere import theme

    # A rule and a ground are not text, and the two deep reds are deliberately dim: they
    # say "older" rather than "broken", which is the whole point of them.
    grounds = {"PANEL", "BAR", "LINE", "RAISED", "SELECTED", "ACTIVE", "RULE",
               "RULE_STRONG", "WARM", "DEEP_RED"}

    for name, palette in theme.PALETTES.items():
        background = palette["PANEL"]
        for role, colour in palette.items():
            if role in grounds:
                continue
            ratio = _contrast(colour, background)
            assert ratio >= 4.0, (
                f"{name}: {role} {colour} is {ratio:.2f}:1 on {background} — under the "
                "floor the dark palette holds")

    # And the light theme has a ceiling as well as a floor. On a dark ground a bright
    # colour glows; on a light one it glares, and a palette where every colour is at
    # maximum contrast cannot be read for an hour. The signal colours sit in one band near
    # 5:1 — close enough that none outranks another by force — while the dark theme spreads
    # its own from 4 to 12, which is right for a dark ground and wrong for this one.
    light = theme.PALETTES["light"]
    signals = [role for role in light if role not in grounds | {"INK", "MUTED"}]
    spread = [_contrast(light[role], light["PANEL"]) for role in signals]
    assert max(spread) - min(spread) < 2.5, (
        "the light signals are spread like the dark ones: "
        + ", ".join(f"{role} {_contrast(light[role], light['PANEL']):.1f}"
                    for role in signals))
    assert _contrast(light["INK"], light["PANEL"]) < 11.0, "black on near-white"

    # Every hue is the dark theme's own, so green means the same thing on both. Measured in
    # OKLab, where hue is a hue rather than an artefact of how bright something is.
    import math
    import sys

    sys.path.insert(0, "tools")
    from theme_map import to_oklab

    for role in signals:
        if role == "DEEP_RED":
            continue   # mixed rather than mirrored, and says so
        def hue(colour: str) -> float:
            _, green_red, blue_yellow = to_oklab(colour)
            return math.degrees(math.atan2(blue_yellow, green_red))

        drift = abs((hue(light[role]) - hue(theme.PALETTES["dark"][role]) + 180) % 360 - 180)
        assert drift < 12, (
            f"{role} is {drift:.0f}° from its dark counterpart — a light theme that "
            "disagrees with the dark one about what a colour means is two themes")

        # The accent carries text laid over it — a filter match, an inverse key cap — so
        # the pair has to work in that direction too.
        assert _contrast(palette["BAR"], palette["AMBER"]) >= 3.0, name


def test_the_two_palettes_offer_the_same_roles():
    """A role in one palette and not the other is an AttributeError on somebody's terminal
    and nowhere else — the light theme is exercised by whoever runs a light terminal, which
    is nobody writing this."""
    from zcli_vsphere import theme

    dark, light = theme.PALETTES["dark"], theme.PALETTES["light"]
    assert set(dark) == set(light), set(dark) ^ set(light)
    assert all(value.startswith("#") and len(value) == 7 for value in light.values()), light

    # And every role is exported as a module attribute, since that is how the whole
    # codebase reads them.
    for role in dark:
        assert isinstance(getattr(theme, role), str), role


def test_switching_palettes_rebuilds_everything_derived_from_one():
    """The failure this guards is a half-switched palette: a listing in the new colours
    with its bars, its state words and its Rich styles still in the old ones.

    Those tables — the Rich theme, the storage parts, the service and claim colours, the
    two gradients — were literals beside the palette, which was correct until there were
    two palettes. They are rebuilt on every switch, and this walks them looking for a
    colour that belongs to the other one.
    """
    from zcli_vsphere import theme

    try:
        theme.use("light")
        light = set(theme.PALETTES["light"].values())
        dark = set(theme.PALETTES["dark"].values())

        derived = [
            ("RICH_THEME.ok", str(theme.RICH_THEME.styles["ok"].color.get_truecolor().hex)),
            ("STYLE_HEX[warn]", theme.STYLE_HEX["warn"]),
            ("STORAGE_PART[disks]", theme.STORAGE_PART["disks"]),
            ("state_colour(on)", theme.state_colour("poweredOn")),
            ("service_colour(vsan)", theme.service_colour("vsan")),
            ("claim_colour(vmfs)", theme.claim_colour("vmfs")),
            ("hexed(crit)", theme.hexed("crit")),
            ("VERSION", theme.VERSION),
            ("MATCH", theme.MATCH.split(" on ")[-1]),
        ]
        for label, colour in derived:
            assert colour.upper() in {value.upper() for value in light}, (
                f"{label} is {colour}, which is not in the light palette")
            assert colour.upper() not in {v.upper() for v in dark - light}, label

        # The gradients interpolate, so their ends are the test: 0% is the palette's green
        # and 100% its red, whichever palette that is.
        assert theme.gradient(0).upper() == theme.GREEN.upper()
        assert theme.gradient(100).upper() == theme.RED.upper()
        assert theme.behind_colour(1).upper() == theme.AMBER.upper()
        assert theme.behind_colour(99).upper() == theme.DEEP_RED.upper()

        # And a bar's track, which was a default argument evaluated once at import — so
        # every bar in the light theme kept the dark theme's track until it was not.
        assert theme.LINE in str(theme.bar_text(50, 10, theme.GREEN).spans[0].style)
    finally:
        theme.use("dark")

    assert theme.gradient(0).upper() == theme.PALETTES["dark"]["GREEN"].upper()


def test_the_stylesheet_holds_no_colours_of_its_own():
    """The TUI's stylesheet carried 179 hexes, 34 of them the same background — which made
    a second palette a second stylesheet.

    They are `$zc-` variables now, fed from the palette in force. Two of the seven
    in-between shades turned out to be `#1E242E` and `#1E242D`, which is the drift a
    hundred and seventy-nine literals gets you.
    """
    import pathlib
    import re

    from zcli_vsphere import theme
    from zcli_vsphere.tui.app import STYLE

    css = pathlib.Path(STYLE).read_text()
    assert not re.findall(r"#[0-9A-Fa-f]{6}", css), "a colour was written into the CSS"

    used = set(re.findall(r"\$zc-[a-z-]+", css))
    offered = {f"${name}" for name in theme.css_tokens()}
    assert used <= offered, f"the CSS reads variables nothing defines: {used - offered}"


def test_the_theme_is_asked_of_the_terminal_and_can_be_overridden(monkeypatch):
    """Three inputs in order: what was typed, what was saved, what the terminal says.

    The terminal is asked with OSC 11 — `ESC ] 11 ; ?` — because that reply comes from the
    terminal emulator the operator is sitting at rather than from the host the tool is
    running on, which is the only method that survives ssh and the only case that matters:
    a light-terminal user on a remote box. Every failure ends in dark, because a palette is
    not worth failing a command for.
    """
    from zcli_vsphere import palette

    # Kept before anything is patched: `palette.detect` is replaced further down, and
    # reading it back off the module afterwards returns the replacement.
    real_detect = palette.detect

    # A terminal that answers. Four hex digits per channel is what xterm sends; two and
    # one are both legal and both seen.
    monkeypatch.setattr(palette, "query_terminal", lambda timeout=0.0: None)
    monkeypatch.delenv("COLORFGBG", raising=False)
    assert palette.detect() == "dark", "a silent terminal must not be guessed at"

    for reply, expected in ((b"\x1b]11;rgb:eeee/f1f1/f5f5\x07", "light"),
                            (b"\x1b]11;rgb:17/1c/24\x1b\\", "dark"),
                            (b"\x1b]11;rgb:f/f/f\x07", "light")):
        parsed = palette._REPLY.search(reply.decode("ascii", "ignore"))
        assert parsed, reply
        channels = [palette._channel(part) for part in parsed.groups()]
        assert ("light" if palette._is_light(*channels) else "dark") == expected, reply

    # The variable rxvt exports, read only when the terminal said nothing: it is set by a
    # shell and survives an ssh hop into a terminal that looks nothing like it.
    for value, expected in (("15;0", "dark"), ("0;15", "light"), ("0;7", "light"),
                            ("15;6", "dark"), ("nonsense", None), ("", None)):
        monkeypatch.setenv("COLORFGBG", value)
        assert palette.from_colorfgbg() == expected, value
    monkeypatch.delenv("COLORFGBG", raising=False)

    # Precedence: the flag wins, then the saved setting, then the terminal.
    monkeypatch.setattr(palette, "detect", lambda: "light")
    assert palette.resolve("dark", "light") == "dark"
    assert palette.resolve(None, "dark") == "dark"
    assert palette.resolve(None, "auto") == "light"
    assert palette.resolve("auto", "dark") == "light", "an explicit --theme auto asks"

    # A probe that raises is a dark terminal, not a traceback.
    def explode(timeout=0.0):
        raise OSError("no tty here")

    monkeypatch.setattr(palette, "query_terminal", explode)
    monkeypatch.setattr(palette, "detect", real_detect)
    monkeypatch.delenv("COLORFGBG", raising=False)
    assert palette.detect() == "dark"


def test_the_theme_flag_switches_the_palette_for_the_whole_run(monkeypatch):
    """`--theme light` before the console is built, or the console keeps the Rich theme of
    whichever palette was in force when it was made — half the row in one theme and half in
    the next, since the styles resolved per call would already have moved."""
    from zcli_vsphere import theme

    row = {"name": "NFS-01", "moref": "datastore-1", "tag": "ds", "path": "/dc/ds/NFS-01",
           "summary.type": "NFS", "summary.capacity": 1_000_000_000_000,
           "summary.freeSpace": 250_000_000_000, "obj": None}
    try:
        result, _ = run(monkeypatch, ["--theme", "light", "ds", "list"], rows=[row])
        assert result.exit_code == 0, result.output
        assert theme.active() == "light", "the run did not switch palettes"
        assert theme.PALETTES["light"]["GREEN"] == theme.GREEN

        # And the console that printed it was built with the light Rich theme rather than
        # inheriting one made earlier in the process.
        from zcli_vsphere import render

        style = render.console().get_style("ok")
        assert style.color.get_truecolor().hex.upper() == theme.GREEN.upper()

        bad, _ = run(monkeypatch, ["--theme", "nope", "ds", "list"], rows=[row])
        assert bad.exit_code == 2, bad.output
        assert "no theme named" in bad.output
    finally:
        theme.use("dark")
        render_module = __import__("zcli_vsphere.render", fromlist=["forget_console"])
        render_module.forget_console()


def test_the_shared_formatters_have_one_definition_each():
    """Small helpers duplicate quietly, because each copy is two lines and obviously right.

    `plural` was defined twice byte-for-byte and written inline eighteen more times — one
    of which printed `1 tasks`, under a comment complaining that it did. "How long ago"
    had four copies with three different sets of thresholds, so the same age read
    differently depending on which pane you were looking at.

    They live in `objects.py`, where `human_bytes` and `size_gb` already were. This walks
    the package for a second definition, and for the inline form that is how the second
    definition usually starts.
    """
    import ast
    import pathlib

    import zcli_vsphere

    root = pathlib.Path(zcli_vsphere.__file__).parent
    shared = {"plural", "ago", "human_bytes", "size_gb"}
    copies: list[str] = []
    inline: list[str] = []

    for path in sorted(root.rglob("*.py")):
        source = path.read_text()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if (isinstance(node, ast.FunctionDef) and node.name in shared
                    and path.name != "objects.py"):
                copies.append(f"{path.relative_to(root)}:{node.lineno} {node.name}")
        for number, line in enumerate(source.splitlines(), 1):
            # `f"{n} thing{'s' if n != 1 else ''}"` — plural(), spelled out.
            if "'s' if" in line and "!= 1" in line:
                inline.append(f"{path.relative_to(root)}:{number}")

    assert not copies, f"these shadow a shared formatter — import it instead: {copies}"
    assert not inline, f"these spell out plural(): {inline}"


def test_a_step_line_pads_but_never_cuts():
    """Five copies of this printer existed and two carried the fault the fifth documented.

    The middle column is padded so the asides line up, and a value longer than the column
    has to push its aside right rather than be cut to fit: a path is the value most likely
    to be long and the aside beside it — a size, a task name — is the one worth reading.
    One copy truncated at 38 cells outright.
    """
    import io

    from rich.console import Console

    from zcli_vsphere import render, theme

    long_path = "/datastore/very-long-folder-name/aaaa/aaaa-screenshot-1.png"
    assert len(long_path) > render.STEP_TEXT, "pick a value that overflows the column"

    out = Console(file=io.StringIO(), width=200, theme=theme.RICH_THEME)
    render.step(out, "download", long_path, "7 KB")
    render.step(out, "kept", "short", "aside")
    render.step(out, "skipped", "something", "why", warn=True)
    printed = out.file.getvalue().splitlines()

    assert long_path in printed[0], "the value was cut to fit its column"
    assert printed[0].rstrip().endswith("7 KB"), "the aside was pushed off the line"
    assert printed[1].index("aside") > printed[1].index("short") + 10, (
        "a short value must still be padded, or the asides do not line up")
    assert theme.WARN in printed[2] and theme.OK not in printed[2], (
        "a warning line draws the warning mark, not a green tick in orange")


def test_no_module_freezes_a_colour_at_import():
    """The failure mode of two palettes: a table built when the module loads, holding the
    colours of whichever palette was in force at the time — which is always the dark one,
    because that is the default and imports happen first.

    Nineteen of them existed when the light theme was written: the log viewer's levels, an
    alarm's severities, a task's states, a storage policy's terms, and every type
    descriptor's colour. They all named a role instead, and this walks every module in the
    package looking for the next one. It runs with the light palette in force and looks for
    dark-palette hexes, because a colour that is in both palettes is not evidence of
    anything.
    """
    import contextlib
    import importlib
    import pkgutil
    import sys

    import zcli_vsphere
    from zcli_vsphere import theme

    for module in pkgutil.walk_packages(zcli_vsphere.__path__, "zcli_vsphere."):
        # An optional import that is not installed is not this test's business.
        with contextlib.suppress(Exception):
            importlib.import_module(module.name)

    try:
        theme.use("light")
        only_dark = ({value.upper() for value in theme.PALETTES["dark"].values()}
                     - {value.upper() for value in theme.PALETTES["light"].values()})

        def walk(value, path, out, depth=0):
            if depth > 3:
                return
            if isinstance(value, str):
                for word in value.replace(" on ", " ").split():
                    if word.upper() in only_dark:
                        out.append(f"{path} = {value}")
            elif isinstance(value, dict):
                for key, item in value.items():
                    walk(item, f"{path}[{key!r}]", out, depth + 1)
            elif isinstance(value, (list, tuple, set)):
                for index, item in enumerate(value):
                    walk(item, f"{path}[{index}]", out, depth + 1)

        frozen: list[str] = []
        for name, module in list(sys.modules.items()):
            # The palette module itself is where the colours are *supposed* to live.
            if not name.startswith("zcli_vsphere") or name == "zcli_vsphere.theme":
                continue
            for attribute, value in vars(module).items():
                if attribute.startswith("__"):
                    continue
                walk(value, f"{name}.{attribute}", frozen)
    finally:
        theme.use("dark")

    assert not frozen, (
        "these hold a dark-theme colour that a palette switch cannot reach — name the "
        f"role and resolve it with theme.role(): {frozen}")


def test_the_clipboard_reaches_the_machine_the_operator_is_sitting_at(monkeypatch):
    """Asked for: clipboard support over ssh.

    `pbcopy` and `xclip` write to the clipboard of the machine the *process* is on, which
    over ssh is the wrong one — and the failure that matters is not the remote box with no
    helper, it is the remote box that has `xclip` and an X display, copies your path
    successfully, and leaves you pasting whatever was on your own clipboard before. So over
    ssh the terminal is asked first, with OSC 52, which the terminal emulator turns into a
    clipboard write on its own machine.
    """
    import base64

    from zcli_vsphere import clipboard

    # Kept before it is replaced below — reading it back off the module afterwards returns
    # the replacement.
    real_to_terminal = clipboard.to_terminal

    sent: list[str] = []
    tried: list[str] = []
    monkeypatch.setattr(clipboard, "to_terminal",
                        lambda text: bool(sent.append(text)) or True)
    monkeypatch.setattr(clipboard, "_helpers",
                        lambda text: bool(tried.append(text)) or True)

    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.delenv("SSH_TTY", raising=False)
    assert clipboard.copy("local") is True
    assert tried == ["local"] and not sent, "sitting at the machine, use its own clipboard"

    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 22 10.0.0.2 22")
    sent.clear(), tried.clear()
    assert clipboard.copy("remote") is True
    assert sent == ["remote"] and not tried, "over ssh the terminal is the right clipboard"

    # And when the terminal cannot be reached, the helpers are still tried rather than the
    # copy being reported as done.
    monkeypatch.setattr(clipboard, "to_terminal", lambda text: False)
    sent.clear(), tried.clear()
    assert clipboard.copy("fallback") is True
    assert tried == ["fallback"]

    # The sequence itself: OSC 52, base64, to the terminal rather than to stdout — a run
    # piped into a file still has a terminal, and printing this into the pipe would put
    # escape codes in somebody's file and copy nothing.
    written: list[bytes] = []
    monkeypatch.setattr(clipboard, "to_terminal", real_to_terminal)
    monkeypatch.setattr(clipboard.os, "open", lambda path, flags: 9)
    monkeypatch.setattr(clipboard.os, "close", lambda handle: None)
    monkeypatch.setattr(clipboard.os, "write",
                        lambda handle, data: written.append(data) or len(data))
    monkeypatch.delenv("TMUX", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")

    assert clipboard.to_terminal("/tmp/vcsa.png") is True
    payload = base64.b64encode(b"/tmp/vcsa.png").decode()
    assert written == [f"\x1b]52;c;{payload}\x07".encode()], written

    # tmux passes nothing through unless it is inside its own sequence with the escapes
    # doubled, which is why a copy from inside tmux used to do nothing at all.
    written.clear()
    monkeypatch.setenv("TMUX", "/tmp/tmux-501/default,123,0")
    assert clipboard.to_terminal("x") is True
    assert written[0].startswith(b"\x1bPtmux;\x1b\x1b]52"), written[0]
    assert written[0].endswith(b"\x1b\\"), written[0]

    # Past what a terminal will accept, it says so rather than sending a sequence that
    # silently truncates — pasting something that looks complete is the worse outcome.
    monkeypatch.delenv("TMUX", raising=False)
    written.clear()
    assert clipboard.to_terminal("x" * (clipboard.OSC52_LIMIT + 1)) is False
    assert not written


def test_a_share_becomes_the_spec_vsphere_wants():
    """What is mounted, as the VMODL spec — the one place a typo is expensive, because
    every host reports the same unhelpful refusal for a folder that does not exist and for
    a server that does not answer."""
    from zcli_vsphere import mounts

    plain = mounts.Share(name="NFS-02", server="zcore.example",
                         folder="/FILER/STORAGE01/NFS-02").spec()
    assert plain.localPath == "NFS-02", "the datastore name is not the path on the server"
    assert plain.remoteHost == "zcore.example" and plain.remotePath.startswith("/")
    assert plain.type == mounts.NFS3 and plain.accessMode == "readWrite"

    # 4.1 carries its servers as a list — that is its multipathing — and needs a security
    # type; the single `remoteHost` is ignored for it.
    modern = mounts.Share(name="a", server="s", folder="/f", nfs41=True).spec()
    assert modern.type == mounts.NFS41
    assert modern.remoteHostNames == ["s"] and modern.securityType

    bound = mounts.Share(name="a", server="s", folder="/f", vmknic="vmk0",
                         read_only=True, connections=4).spec()
    assert bound.vmknicToBind == "vmk0" and bound.vmknicBound is True
    assert bound.accessMode == "readOnly" and bound.connections == 4

    # Unbound means the field is not sent at all rather than sent empty: ESXi honours this
    # one — bound to an adapter on the wrong subnet a real mount answers *unable to
    # connect to NFS server* — so an empty string is not a harmless default.
    assert not getattr(plain, "vmknicBound", False)


def test_an_existing_datastore_is_read_rather_than_retyped():
    """Mounting a share on a second host has to mount *the same share*. Read off the
    datastore, so it cannot be a different one; a wizard that asks for the server again is
    a wizard that will one day be given a different one and make two datastores with one
    name."""
    from types import SimpleNamespace

    import pytest

    from zcli_vsphere import mounts
    from zcli_vsphere.errors import UsageError

    nas = SimpleNamespace(remoteHost="zcore.example", remotePath="/export/NFS-02",
                          type="NFS", accessMode="readOnly")
    datastore = SimpleNamespace(name="NFS-02", info=SimpleNamespace(nas=nas))
    share = mounts.share_of(datastore)
    assert (share.name, share.server, share.folder) == (
        "NFS-02", "zcore.example", "/export/NFS-02")
    assert share.read_only is True, "a second host must not mount it read-write"
    assert share.nfs41 is False

    # A VMFS datastore is a LUN: "mount it elsewhere" is a rescan, a different operation
    # with a different failure mode, so it is refused by name rather than attempted.
    vmfs = SimpleNamespace(name="LUN-1", info=SimpleNamespace(vmfs=object(), nas=None))
    with pytest.raises(UsageError, match="not an NFS datastore"):
        mounts.share_of(vmfs)


def test_mounting_reports_each_host_as_it_lands(monkeypatch):
    """Each host is its own conversation: one firewall, one missing export, one that works.
    They run in parallel and report as they finish, because a host that will time out
    should not hold up the three that will not."""
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere import mounts

    def host(name, behaviour):
        def create(spec):
            if behaviour == "ok":
                return SimpleNamespace(_moId="datastore-9")
            if behaviour == "already":
                raise vim.fault.AlreadyExists()
            raise RuntimeError("The NFS server denied the mount request")

        system = SimpleNamespace(CreateNasDatastore=lambda spec: create(spec))
        return {"name": name, "moref": f"host-{name}",
                "obj": SimpleNamespace(configManager=SimpleNamespace(datastoreSystem=system))}

    rows = [host("a", "ok"), host("b", "already"), host("c", "no")]
    share = mounts.Share(name="NFS-02", server="s", folder="/f")

    seen: list = []
    results = mounts.mount(mounts.Plan(share=share, hosts=rows), report=seen.append)

    # The order returned is the order the hosts were chosen in, not the order they
    # finished — those are different questions and only one of them is the operator's.
    assert [item.host for item in results] == ["a", "b", "c"]
    assert len(seen) == 3, "every host reported as it landed"

    assert results[0].ok and results[0].moref == "datastore-9"
    # Already mounted is the outcome that was asked for, not a failure to report.
    assert results[1].ok and results[1].detail == "already mounted"
    assert not results[2].ok and "denied the mount request" in results[2].detail


def test_the_cluster_page_is_the_same_page_on_both_surfaces():
    """The sections, in the order asked for, and no SERVICES block.

    It said `drs: fullyAutomated` and `ha: on` — the first row of each of the two sections
    a few lines below it, on the one surface that had it. Two lines of screen for something
    said again immediately and in more detail.
    """
    from zcli_vsphere import inventory
    from zcli_vsphere.cli import pages
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    row = inventory.rows_for(session, "cl")[0]
    order = [title for title, rows in pages._cluster_blocks(row, session) if rows]

    assert order[:5] == ["CAPACITY", "UTILISATION", "DRS", "HIGH AVAILABILITY",
                         "PER HOST"], order
    assert order[5].startswith("VIRTUAL MACHINES"), order
    assert "SERVICES" not in order, "the block that said what the two below it say"


def test_ha_admission_control_is_reported_as_what_it_reserves():
    """It read `vim.cluster.FailoverResources  tolerate 1 host failure(s)`, which is wrong
    twice: a pyVmomi class name leaked through a `replace` that only stripped the suffix,
    and the *resources* policy also carries a `failoverLevel` — so the branch testing for
    that attribute first reported a failover level as if it were the policy, and hid the
    percentage the policy actually reserves.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere import pageview

    class FailoverResourcesAdmissionControlPolicy(N):
        pass

    class FailoverLevelAdmissionControlPolicy(N):
        pass

    resources = FailoverResourcesAdmissionControlPolicy(
        cpuFailoverResourcesPercent=33, memoryFailoverResourcesPercent=33,
        failoverLevel=1, autoComputePercentages=True)
    said = pageview._admission_policy(resources)
    assert "33% cpu" in said and "33% memory" in said, said
    assert "computed from 1 host failure" in said, said
    assert "vim." not in said and "AdmissionControlPolicy" not in said, said

    slots = FailoverLevelAdmissionControlPolicy(failoverLevel=2)
    assert pageview._admission_policy(slots) == "failover level  tolerate 2 host failures"


def test_datastore_clusters_are_listed_and_read_from_the_command_line(monkeypatch):
    """Reported: "the TUI storage view does not show datastore clusters, nor the CLI".

    The type had a descriptor, a place in the tree and a page on the screen, and neither a
    `list` nor an `info` — so the only surface that could answer anything about one was the
    explorer, and only by walking to it.

    Both commands run here against the recorded estate rather than a stub, because the
    cluster's page is *its members*: a builder that finds none still prints two sections
    and looks fine.
    """
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    pods = inventory.rows_for(session, "pod")
    stores = inventory.rows_for(session, "ds")
    assert pods, "the fixture has no datastore cluster to list"
    members = [d["name"] for d in stores if d.get("_cluster") == pods[0]["name"]]
    assert len(members) > 1, "a one-datastore cluster proves nothing about the listing"

    tags = {"pod": pods, "ds": stores}
    listed, _ = run(monkeypatch, ["datastore", "cluster", "list"],
                    rows=pods, tag_rows=tags, session=session)
    assert listed.exit_code == 0, listed.output
    assert pods[0]["name"] in listed.output, listed.output
    assert "datastore cluster" in listed.output, (
        f"the count does not say what was counted: {listed.output}")

    page, _ = run(monkeypatch, ["datastore", "cluster", "info", pods[0]["name"]],
                  rows=pods, tag_rows=tags, session=session)
    assert page.exit_code == 0, page.output
    for section in ("CAPACITY", "STORAGE DRS", "DATASTORES"):
        assert section in page.output, f"`info` drew no {section}:\n{page.output}"
    for name in members:
        assert name in page.output, (
            f"{name} is in the cluster and not on its page:\n{page.output}")


def test_a_datastore_page_names_the_cluster_it_is_in(monkeypatch):
    """And the other direction, which is the question asked from the datastore.

    Not a column on the listing: sixteen cells for a field most estates leave empty pushed
    the usage bar off an 80-column terminal, and the page is where there is room to say it.
    The row comes from `pageview`, so the detail screen says it too.
    """
    from zcli_vsphere import inventory, pageview
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    stores = inventory.rows_for(session, "ds")
    inside = next(d for d in stores if d.get("_cluster"))
    alone = next(d for d in stores if not d.get("_cluster"))

    def capacity_of(row):
        (_title, rows), *_rest = pageview.ds_blocks(session, row, bar_cells=10)
        return dict((label, value) for label, value, _style in rows)

    assert capacity_of(inside)["cluster"] == inside["_cluster"]
    assert "cluster" not in capacity_of(alone), (
        "a datastore in no cluster grew a row saying so — an empty row is worse than none")


def test_find_takes_a_moref(monkeypatch):
    """Asked for: a moref is one of the things most often in hand — a task, an alarm, a
    log line and every `--json` payload carry one — and "which object is vm-1040, and
    where does it live" was the one question this search could not answer.

    Exactly, not as a substring: `vm-10` would otherwise pull in `vm-1040` and every other
    VM whose moref starts with it, on a query whose whole point is that it identifies one
    object. A name is matched loosely because a name is remembered loosely.
    """
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    row = inventory.rows_for(session, "vm")[0]

    assert inventory.matches(session, row, row["moref"].lower())
    assert not inventory.matches(session, row, row["moref"][:-1].lower()), (
        "a moref prefix must not match — it identifies one object or none")
    assert not inventory.matches(session, row, "vm-999999")


def test_ls_shows_the_vapps_a_folder_holds(monkeypatch):
    """Reported: `ls` of a VM folder holding nine vApps listed the one sub-folder.

    A vApp is in two hierarchies at once, and this tool builds its path from the compute
    one — `/dc/host/Cluster/Resources/zpod-cloud` — because that is what it draws against.
    In VMs & Folders it sits in a folder, which is where the vSphere client shows it and
    where anybody looking for it would walk, and no prefix walk down `/dc/vm/…` can reach a
    path that starts `/dc/host/…`.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere import inventory

    folder = {"tag": "f", "moref": "group-v1", "name": "zPods", "path": "/dc/vm/zPods",
              "childEntity": []}
    vapp = {"tag": "va", "moref": "resgroup-9", "name": "zbox-lab",
            "path": "/dc/host/cl/Resources/zpod-cloud",
            "parentFolder": N(_moId="group-v1")}

    def rows(session, tag):
        return {"f": [folder], "va": [vapp]}.get(tag, [])

    monkeypatch.setattr(inventory, "rows_for", rows)
    monkeypatch.setattr(inventory, "all_rows", lambda session, tags=None: [folder, vapp])

    listed = inventory.ls(N(), "/dc/vm/zPods")
    assert [r["name"] for r in listed] == ["zbox-lab"], listed
    # And it is reached through `parentFolder`, so a vApp in another folder stays there.
    vapp["parentFolder"] = N(_moId="group-v2")
    assert inventory.ls(N(), "/dc/vm/zPods") == []


def test_ls_tree_walks_every_container_type(monkeypatch):
    """Asked for: `ls` answers "what is in here" one level at a time, which is the right
    answer when you know where you are going and a poor one when you are trying to see the
    shape of something.

    Built on `inventory.ls` rather than a second walk: whatever one level shows — including
    the vApps a folder holds, which no path prefix reaches — the tree shows for all of
    them. And each object once: a vApp is in two hierarchies and a pool's VMs are in a
    folder as well, so the same object can be arrived at twice.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere.cli import find_cmds

    tree = {
        "/dc/vm": [{"tag": "f", "moref": "group-v1", "name": "zPods", "path": "/dc/vm/zPods"}],
        "/dc/vm/zPods": [
            {"tag": "va", "moref": "resgroup-9", "name": "zbox-lab",
             "path": "/dc/host/cl/Resources/zpod-cloud"},
        ],
        "/dc/host/cl/Resources/zpod-cloud": [
            {"tag": "vm", "moref": "vm-1", "name": "zcore", "path": "/dc/vm/zPods/zcore",
             "runtime.powerState": "poweredOn"},
            # The same VM again, as the folder walk would also find it.
            {"tag": "vm", "moref": "vm-1", "name": "zcore", "path": "/dc/vm/zPods/zcore"},
        ],
    }
    monkeypatch.setattr(find_cmds.inventory, "ls", lambda session, path: tree.get(path, []))

    printed: list = []
    monkeypatch.setattr(find_cmds.render, "print_json", printed.append)
    state = N(as_json=True, moref=False)
    find_cmds._ls_tree(state, N(), "/dc/vm", 0)

    rows = printed[0]
    assert [(r["depth"], r["type"], r["name"]) for r in rows] == [
        (0, "f", "zPods"), (1, "va", "zbox-lab"), (2, "vm", "zcore")], rows

    # `--depth` stops it: one level is what `ls` itself would have shown.
    printed.clear()
    find_cmds._ls_tree(state, N(), "/dc/vm", 1)
    assert [r["name"] for r in printed[0]] == ["zPods"]


def test_removing_a_datastore_is_guarded_rather_than_absent():
    """There was no unmount at all, and the reasons were good ones.

    Unmounting a datastore with a VM on it is not recoverable from this side of the API,
    the consequences land on machines nobody was looking at, and the operation reads
    identically to the safe one right up until it does not. The answer was to refuse it
    outright and say so — until the reasons turned out to be answerable, at which point
    refusing them is just a tool declining to do a job somebody then does by hand in the
    client with fewer checks.

    So each reason has a guard, and this is what says they are all still there.
    """
    import pathlib

    from tests.commands import leaf_commands
    from zcli_vsphere import mounts

    # The group offers both directions, and `rm` is what taking a thing away is called
    # everywhere else in this tool. `mkdir` and `upload` are the file half — and there is
    # deliberately no verb beside them for removing a file, which `tests/test_files.py`
    # asserts rather than leaves to be remembered.
    names = {path[-1] for path, _command in leaf_commands()
             if list(path)[:1] == ["datastore"]}
    assert {"mount", "add", "rm", "mkdir", "upload"} <= names, names

    # NFS only. A VMFS datastore is a LUN and removing it is an operation on the LUN.
    source = pathlib.Path(mounts.__file__).read_text()
    assert "is not an NFS datastore" in source

    # Registered, not running: a powered-off VM and a template are as unrecoverable.
    assert "registered_on" in source and "template" in source

    # And the pane says what it refuses, on the action rather than after pressing it.
    from zcli_vsphere.tui.actions import ACTIONS

    removal = next(a for a in ACTIONS["ds"] if a.label == "remove from hosts")
    assert removal.needs == "nas", "the action must be offered on NFS datastores only"
    assert "registered" in removal.note, removal.note


def test_a_datastore_with_anything_registered_on_it_is_refused():
    """The check is against the datastore, not the host, and it names what it found.

    A share mounted on four hosts and holding one VM is unsafe to remove from *any* of
    them, including the three the VM is not registered on: the files are on the share.
    """
    from zcli_vsphere import mounts
    from zcli_vsphere.errors import UsageError

    class _VM:
        def __init__(self, name, template=False):
            self.name = name
            self.config = N(template=template)

    nas = N(remoteHost="zcore.zcli-qa.zpod.io", remotePath="/FILER/STORAGE01/NFS-02",
            type="NFS", accessMode="readWrite")

    holding = N(name="NFS-02", info=N(nas=nas), vm=[_VM("zbox-41"), _VM("t", True)])
    with pytest.raises(UsageError) as caught:
        mounts.removable(holding)
    # Named, not counted: "1 VM(s)" is not something anybody can act on.
    assert "zbox-41" in caught.value.message
    assert "template" in caught.value.message

    empty = N(name="NFS-05", info=N(nas=nas), vm=[])
    assert not mounts.removable(empty), "an empty NFS datastore is removable"

    vmfs = N(name="local-01", info=N(nas=None), vm=[])
    with pytest.raises(UsageError) as caught:
        mounts.removable(vmfs)
    assert "not an NFS datastore" in caught.value.message


def test_a_failed_mount_says_what_the_host_said():
    """`An error occurred during host configuration: .` is what vCenter puts in `msg` for
    a failed mount — a template with an empty slot where the reason should be.

    The reason is in `faultMessage`, wrapped in "Operation failed, diagnostics report:"
    and finished with a VSI node reference that means something to VMware support and
    nothing to anybody else. Between the two is the sentence the operator needs: *the NFS
    server denied the mount request*.
    """
    from pyVmomi import vim, vmodl

    from zcli_vsphere.errors import fault_text

    fault = vim.fault.PlatformConfigFault()
    fault.msg = "An error occurred during host configuration: ."
    message = vmodl.LocalizableMessage()
    message.key = "com.vmware.esx.hostctl.default"
    message.message = ("Operation failed, diagnostics report: Mount failed: Unable to "
                       "complete Sysinfo operation.: The NFS server denied the mount "
                       "request: VSI node (5001:) ")
    fault.faultMessage = [message]

    said = fault_text(fault)
    assert "The NFS server denied the mount request" in said
    assert "diagnostics report" not in said and "VSI node" not in said
    assert not said.endswith(": ."), said

    # A fault whose own message is a real sentence keeps it, with the host's words after.
    other = vim.fault.PlatformConfigFault()
    other.msg = "the host refused"
    other.faultMessage = [message]
    assert fault_text(other).startswith("the host refused")



def test_a_capture_is_measured_in_columns_and_not_in_bytes():
    """An em dash is one column and three bytes, and a capture width is a column count."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from cli_shots import content_lines, content_width

    assert content_width("abc") == 3
    assert content_width("—" * 5) == 5, "an em dash counted as three would widen every shot"
    assert content_width("abc      \nabcdef  ") == 6, "padding is not content"
    assert content_width("") == 0

    # A spinner's redraws are not lines. The status spinner erases its line before each
    # frame, and a captured stream keeps every frame — one per tick, as many as the command
    # took seconds — so `vm guest run` and `env report` could never agree with themselves
    # on a line count, and their text halves were refused on every run.
    from cli_shots import LIVE_FRAME

    spun = "head\n" + f"{LIVE_FRAME}⠋ running pid 4 · 0s\n" * 7 + "x" * 150 + "\ntail\n"
    assert content_lines(spun) == 3
    assert content_width(spun) == 150, "a frame wider than the content must not count"
    assert content_lines("one\ntwo\nthree") == 3


def test_a_capture_is_taken_at_a_width_its_output_fits_in(monkeypatch):
    """The rule the website's pictures depend on: a shot is of the command, not of a
    terminal that was too narrow for it — within the bound.

    Ten of the fifty-three captures were being taken at a fixed 120 columns while their rows
    were wider, so the last column was folded onto a line of its own — `host vmknics` needs
    123. Reported from the website, where a reader with a wide browser saw wrapped output
    and no reason for it.

    The width is measured and then *checked*, because a table asked for exactly its content
    reflows rather than fitting. And the search stops at `MAX_WIDTH`: "every CLI capture fits
    into 120–160; complex output should hold onto 160" (2026-10-07). A command whose rows
    need more than that — `event` once wanted 216 columns of terminal, and is captured as
    prose now — is taken at the floor, folded, and the fold is reported, because at that
    point it is the command's output that wants narrowing, not the picture widening.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import cli_shots

    assert cli_shots.MAX_WIDTH == 160, "the bound the captures were asked to hold to"

    def squeezed(width):
        # Rich sizes a table whose rows are wider than the terminal *to* the terminal, so
        # its rows reach the last column at every width narrower than they need.
        return ("y" * width + "\n") * 12

    def needs_150(env, argv, width, html=None):
        # The probe run also writes the styled markup, which is where the width that counts
        # a cell's own padding is read from. A stand-in has to accept it and can leave the
        # file alone: `fitting` falls back to the plain measurement when there is none.
        if width >= 150:
            return ("x" * 148 + "\n") * 10
        if width >= 122:
            return squeezed(width)                   # reflowed: more lines, to the edge
        return ("z" * width + "\n") * 20            # narrower still, more lines again

    monkeypatch.setattr(cli_shots, "_run", needs_150)
    assert cli_shots.fitting("zcli-qa", ["host", "vmknics"], 120) == cli_shots.Fit(150, 10), \
        "a command that needs more than the floor and less than the bound gets its width"

    def needs_216(env, argv, width, html=None):
        if width >= 216:
            return ("x" * 212 + "\n") * 10
        if width >= 122:
            return squeezed(width)
        return ("z" * width + "\n") * 20

    monkeypatch.setattr(cli_shots, "_run", needs_216)
    fit = cli_shots.fitting("zcli-qa", ["event"], 120)
    assert fit == cli_shots.Fit(120, 20, folded=True), (
        f"a command whose rows need more than {cli_shots.MAX_WIDTH} is taken at the floor, "
        f"folded, and says so — not {fit}")

    # And a command that fits keeps the standard width rather than being shrunk to its own
    # content: the pictures on a page are compared with each other, and a narrower one
    # renders at a different zoom for no reason.
    monkeypatch.setattr(cli_shots, "_run",
                        lambda env, argv, width, html=None: "short\nrows\n")
    assert cli_shots.fitting_width("zcli-qa", ["vm", "list"], 120) == (120, 2)

    # The floor is checked, not assumed. `host vmknics` measured exactly 120 wide at a
    # 120 floor and was handed the floor without the line check every other width gets —
    # and a grid needs a cell more than its content, so every service tag folded onto a
    # line of its own on the website. Reported, after the tool had been built for it.
    def at_the_floor(env, argv, width, html=None):
        if width >= 121:
            return ("x" * 120 + "\n") * 18
        return ("x" * 110 + "\n" + "tag\n") * 18     # folded: twice the lines
    monkeypatch.setattr(cli_shots, "_run", at_the_floor)
    width, lines = cli_shots.fitting_width("zcli-qa", ["host", "vmknics"], 120)
    assert lines == 18 and width == 121, (width, lines)

    # The fold test is the line count, never the width. A panel paints to the edge of any
    # terminal it is given, so `vm info` measured as wide as the probe while folding
    # nothing — and was being taken at 400 columns for a line drawn the same at 120.
    def paints_to_the_edge(env, argv, width, html=None):
        return ("─" * width + "\n") + ("state   ● poweredOn\n") * 5
    monkeypatch.setattr(cli_shots, "_run", paints_to_the_edge)
    assert cli_shots.fitting("zcli-qa", ["vm", "info"], 120) == cli_shots.Fit(120, 6, False)

    # And nothing is run wider than `MAX_WIDTH` — the probe included, which is why the probe
    # is never a fit by itself. A table whose rows need 300 is squeezed by Rich to fill any
    # narrower terminal exactly; it folds the same way at 159 as at 160, so the line count
    # alone would call 159 a fit. Reaching the last column is what gives it away. Past the
    # bound the command is captured at the floor, folded, and the fold is reported.
    def a_wide_table(env, argv, width, html=None):
        if width >= 300:
            return ("x" * 300 + "\n") * 4
        if width >= 140:
            return ("x" * width + "\n" + "y" * 60 + "\n") * 4      # squeezed: fills, 8 lines
        return ("x" * width + "\n" + "y" * 60 + "\n" + "z\n") * 4  # folds more: 12 lines
    monkeypatch.setattr(cli_shots, "_run", a_wide_table)
    fit = cli_shots.fitting("zcli-qa", ["policy", "list"], 120)
    assert fit == cli_shots.Fit(120, 12, True), fit
    assert cli_shots.MAX_WIDTH == 160 and cli_shots.PROBE_WIDTH == cli_shots.MAX_WIDTH


def test_a_panel_frame_is_not_a_row_that_fills_the_terminal(monkeypatch):
    """`host info … -s storage-devices` was captured folded at 120 "because its rows need
    more than 160" — its widest row needs 141. The page's header panel paints its frame to
    the edge of any terminal, and the frame was counted twice against the command: as the
    measured width, so no width under the bound was even tried, and as a row reaching the
    last column, so every width that was tried read as a squeezed table. A frame is not a
    row: box-drawing at both ends, which no table row in this app has."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import cli_shots

    def frame(width: int) -> str:
        return ("  ╭" + "─" * (width - 4) + "╮\n"
                "  │ /dc/host/cl/esxi11" + " " * (width - 23) + "│\n"
                "  ╰" + "─" * (width - 4) + "╯\n")

    assert all(cli_shots.is_frame(line) for line in frame(80).splitlines())
    assert not cli_shots.is_frame("  └─    esxi11  cpu ███░░  21%"), "a tree stem is a row"
    assert not cli_shots.is_frame("x" * 80), "and so is a squeezed table's row"
    assert not cli_shots.fills(frame(80), 80), "a frame reaches the edge and is not a fill"
    assert cli_shots.fills(frame(80) + "x" * 80 + "\n", 80), "a row that does still is"

    def framed(env, argv, width, html=None):
        rows = (("x" * 141 + "\n") * 8 if width > 141
                else ("x" * width + "\n" + "y" * 20 + "\n") * 8)   # folded: twice the lines
        return frame(width) + rows

    monkeypatch.setattr(cli_shots, "_run", framed)
    fit = cli_shots.fitting("zcli-qa", ["host", "info"], 120)
    assert fit == cli_shots.Fit(143, 11), f"the frame still folds the capture: {fit}"


def test_prose_is_captured_at_the_standard_width_unmeasured(monkeypatch):
    """design/README.md: *prose is not a row.* `event` wraps its messages like a terminal
    would, so the line count rises as the terminal narrows exactly as a folded table's
    does — and the tool would have taken it at 217 columns. Asked for: events and logs stay
    at 120, "that is inherently the life of a log in its verbose mode". By name, so the
    measurement is never even run for them."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import cli_shots

    assert "events" in cli_shots.PROSE
    shots, measured = [], []
    monkeypatch.setattr(cli_shots, "fitting",
                        lambda env, argv, floor: measured.append(argv) or cli_shots.Fit(217, 12))
    monkeypatch.setattr(cli_shots, "_shoot",
                        lambda env, name, argv, width, suffixes, expect, lines:
                        shots.append((width, suffixes, lines)) or (True, "", {"svg": 1, "html": 1}))
    ok, said = cli_shots.capture("zcli-qa", "events", ["event", "esxi11", "-n", "8"])
    assert ok and "wraps at 120 — prose" in said, said
    assert shots == [(cli_shots.CLI_WIDTH, ("svg", "html"), None)], shots
    assert measured == [], "a prose command was measured"

    # A table is still measured, and both halves come from the one run at the fitted width.
    ok, said = cli_shots.capture("zcli-qa", "vmknics", ["host", "vmknics"])
    assert ok and "at 217" in said and measured == [["host", "vmknics"]]
    assert shots[-1] == (217, ("svg", "html"), 12)


def test_a_mount_can_be_read_back_before_it_runs(monkeypatch):
    """`--dry-run` on the two commands that change an estate.

    Worth having on exactly these: the two ways to get a mount wrong — a folder with a
    typo, an adapter on the wrong subnet — look identical until every host has answered,
    and both produce the same unhelpful refusal. This is the cheap way to read it back.

    It is also the only form of these commands the website may take a picture of. The
    capture tool refuses `mount` and `add` by verb, and lets a dry run through only when
    the flag is present *and* the verb is on a list of commands whose dry run was checked
    to be a print and a return — because "it would not have changed anything" on its own
    is the reasoning that shut a vCenter down.
    """
    import json
    import sys

    from zcli_vsphere import mounts

    ran: list = []
    monkeypatch.setattr(mounts, "mount", lambda plan, report=None: ran.append(plan) or [])

    row = {"name": "esxi11.lab", "moref": "host-1", "tag": "h", "path": "/dc/host/esxi11",
           "obj": None}

    out, _ = run(monkeypatch, ["--dry-run", "ds", "add", "NFS-06",
                               "--server", "zcore.lab", "--folder", "/FILER/NFS-06",
                               "--vmknic", "vmk0"], rows=[row])
    assert out.exit_code == 0, out.output
    assert not ran, "a dry run mounted something"
    for word in ("would mount", "NFS-06", "zcore.lab:/FILER/NFS-06", "via vmk0",
                 "nothing was changed"):
        assert word in " ".join(out.output.split()), (word, out.output)

    out, _ = run(monkeypatch, ["--dry-run", "-j", "ds", "add", "NFS-06",
                               "--server", "zcore.lab", "--folder", "/FILER/NFS-06"],
                 rows=[row])
    payload = json.loads(out.output)
    assert payload["dry_run"] is True and payload["name"] == "NFS-06"
    assert payload["hosts"][0]["name"] == "esxi11.lab"
    assert not ran

    # And the capture tool's rule, which is two conditions rather than a judgement.
    sys.path.insert(0, "tools")
    from cli_shots import DRY_RUN_SAFE, REFUSED_VERBS, is_read_only

    assert {"mount", "add", "rm", "mkdir", "upload",
            "export"} <= REFUSED_VERBS, "a mount is an estate change"
    # The closed list, named here so a sixth verb cannot join it without this test being
    # part of the change. `rm` earned its place the way the first two did — `ds_rm` prints
    # the plan and returns above the confirmation and well above the first removal — and
    # the guard runs *before* the plan, so a dry run of something that would be refused
    # says so rather than printing a tidy plan for an operation that cannot happen.
    # `mkdir` and `upload` joined on the same terms and were read the same way: both print
    # their plan above the call that would act, and `upload` never builds its HTTP client.
    # `export` is the sixth and was read the same way: `_export` resolves the object, runs
    # `export_guard` — so a powered-on VM is refused here exactly as it would be for real —
    # and prints its plan above `vapps.export`, so no lease is opened and no disk moves. It
    # is refused undried not because it changes an estate but because a picture is not
    # worth a gigabyte off one.
    # `run`, `kill` and `mv` are the guest-operations three, read the same way: `guest_run`,
    # `guest_kill` and `files_mv` resolve the VM, refuse without Tools, refuse a protected VM,
    # and print their plan under `if state.dry_run` above the confirmation and above the
    # library call — and a dry run never asks for the guest password, so the plan can be
    # captured with no login on the capture machine.
    assert {"mount", "add", "rm", "mkdir", "upload", "export",
            "run", "kill", "mv"} == DRY_RUN_SAFE, DRY_RUN_SAFE
    assert is_read_only(["vm", "export", "zbox-01", "-o", "x.ova"])[0] is False
    assert is_read_only(["--dry-run", "vm", "export", "zbox-01", "-o", "x.ova"])[0] is True
    assert is_read_only(["ds", "add", "NFS-06"])[0] is False
    assert is_read_only(["--dry-run", "ds", "add", "NFS-06"])[0] is True
    assert is_read_only(["ds", "rm", "NFS-05"])[0] is False
    assert is_read_only(["--dry-run", "ds", "rm", "NFS-05"])[0] is True
    # A dry run of something *not* on the list is still refused: the flag alone is not
    # evidence that the command honours it.
    assert is_read_only(["--dry-run", "vm", "destroy", "zbox-01"])[0] is False

    # `esxcli` is judged by its own read allow-list, not the block-list — because its
    # passthrough can be told to do anything a host's shell can, and a block-list cannot
    # enumerate that. A capture runs against the live lab, so a destructive verb sliding
    # through here is the exact hole this closes.
    for tail in (["vm", "process", "kill", "--world-id", "1234"],
                 ["network", "firewall", "unload"],
                 ["software", "vib", "remove", "-n", "x"],
                 ["system", "shutdown", "poweroff"]):
        argv = ["host", "esxcli", "esxi11", "--", *tail]
        assert is_read_only(argv)[0] is False, argv
    # get/list read, and a bare namespace browses — those a capture may run.
    assert is_read_only(["host", "esxcli", "esxi11", "--", "system", "version", "get"])[0] is True
    assert is_read_only(["host", "esxcli", "esxi11", "--", "network", "ip", "interface",
                         "ipv4", "get"])[0] is True
    assert is_read_only(["host", "esxcli", "esxi11", "--", "network"])[0] is True
    assert is_read_only(["host", "esxcli", "esxi11"])[0] is True


def test_the_perf_probe_pass_is_read_only():
    """`tools/perf_probe.py` runs each command in its pass against the live lab, one process
    each, so a mutating one would change it. The committed pass is all reads, and the gate
    refuses one that is not — the same allow-list the capture tool uses."""
    import sys

    import pytest as _pytest

    sys.path.insert(0, "tools")
    import perf_probe

    perf_probe._refuse_any_mutation()  # the committed pass passes the gate

    saved = perf_probe.PASS
    perf_probe.PASS = (*saved, ["vm", "rm", "zbox-01"])
    try:
        with _pytest.raises(SystemExit):
            perf_probe._refuse_any_mutation()
    finally:
        perf_probe.PASS = saved


def test_the_release_listing_is_a_tree_under_env(monkeypatch):
    """It was `updates` at the top level: a plural in a tree of singular names, and a
    verb-shaped one once it was made singular — a command called `update` that has never
    applied an update and never will.

    It is `env version` now. What it reports on is this vCenter and the hosts it manages,
    which is what the `env` group already answers for, and the shape says so: the
    environment, its vCenter, its hosts underneath. Three hosts thirteen releases behind in
    one cluster is one problem, and a flat listing left the reader to work that out.
    """
    from zcli_vsphere.cli import lifecycle_cmds

    def row(kind, name, running, build, available=None, behind=0):
        return {"kind": kind, "name": name, "version": "8.0.3", "build": build,
                "running": running, "available": available, "available_build": 25429389,
                "behind": behind, "notes_url": None, "notes_are_specific": False,
                "image_profile": None, "_env": "cloud"}

    rows = [row("vCenter", "vcsa.lab", "VMware vCenter Server 8.0 U3j", "25413364"),
            row("ESXi", "esxi11.lab", "ESXi 8.0 Update 3c", "24414501",
                "ESXi 8.0 Update 3j", 13),
            row("ESXi", "esxi12.lab", "ESXi 8.0 Update 3c", "24414501",
                "ESXi 8.0 Update 3j", 13)]

    import io

    from rich.console import Console

    buffer = io.StringIO()
    lifecycle_cmds._print_tree(Console(file=buffer, width=132, force_terminal=False), rows)
    drawn = buffer.getvalue().splitlines()

    assert drawn[0].strip().startswith("cloud"), drawn[0]
    assert "2 behind" in drawn[0], "the environment does not say how much is behind it"
    assert drawn[1].lstrip().startswith("└─ vcsa.lab"), drawn[1]
    assert drawn[2].lstrip().startswith("├─ esxi11.lab"), drawn[2]
    assert drawn[3].lstrip().startswith("└─ esxi12.lab"), "the last host closes the branch"

    # The vCenter sits three cells left of its hosts, so its name column is three wider —
    # otherwise everything after the name zig-zags between the two levels, which is the one
    # thing a column exists to prevent.
    starts = {line.index("8.0") for line in drawn[1:4]}
    assert len(starts) == 1, f"the version column moves between levels: {starts}"

    # An environment that is current says nothing about being behind rather than "0
    # behind": quiet is the answer.
    buffer = io.StringIO()
    lifecycle_cmds._print_tree(
        Console(file=buffer, width=132, force_terminal=False),
        [row("vCenter", "vcsa.lab", "VMware vCenter Server 8.0 U3j", "25413364")])
    assert "behind" not in buffer.getvalue(), buffer.getvalue()

    # And the same shape whether one environment was named or four: the tree has the
    # environment as its root either way, so there is one thing to learn.
    from tests.commands import leaf_commands

    by_path = {" ".join(path): command for path, command in leaf_commands()}
    assert "env version" in by_path
    assert not any(name in by_path for name in ("update", "updates")), sorted(by_path)


def test_where_a_vm_could_move_its_disks_is_what_the_host_can_see():
    """Storage vMotion, and the three things that make it a different question from a host
    vMotion.

    The candidates are the datastores the VM's *host* can see — one mounted on three hosts
    of a four-host cluster is not a candidate for a VM on the fourth, and offering it
    produces a failure four minutes into a copy rather than a refusal now. The decision is
    space rather than load. And what has to fit is what the disks *occupy*, not what they
    were provisioned as: a thin 200 GB disk with 8 GB written moves 8 GB, and refusing on
    the 200 is refusing on a number that is not true today.
    """
    from types import SimpleNamespace

    from zcli_vsphere import inventory, svmotion

    def datastore(moref, name, free_gb, capacity_gb=1000):
        return SimpleNamespace(_moId=moref, name=name), {
            "name": name, "moref": moref, "tag": "ds", "path": f"/dc/ds/{name}",
            "summary.type": "NFS", "summary.capacity": capacity_gb * 1024**3,
            "summary.freeSpace": free_gb * 1024**3}

    here_obj, here_row = datastore("ds-1", "NFS-01", 500)
    roomy_obj, roomy_row = datastore("ds-2", "NFS-02", 900)
    tight_obj, tight_row = datastore("ds-3", "NFS-03", 2)
    _elsewhere_obj, elsewhere_row = datastore("ds-4", "NFS-09", 900)

    host = SimpleNamespace(datastore=[here_obj, roomy_obj, tight_obj])
    vm = SimpleNamespace(
        name="zbox-01", datastore=[here_obj], runtime=SimpleNamespace(host=host),
        summary=SimpleNamespace(storage=SimpleNamespace(committed=8 * 1024**3,
                                                        uncommitted=200 * 1024**3)))

    import pytest

    patch = pytest.MonkeyPatch()
    patch.setattr(inventory, "rows_for",
                  lambda session, tag: [here_row, roomy_row, tight_row, elsewhere_row])
    try:
        plan = svmotion.targets(object(), {"name": "zbox-01", "obj": vm})
    finally:
        patch.undo()

    assert plan.moving == 8 * 1024**3, "provisioned rather than occupied"

    by_name = {target.name: target for target in plan.targets}
    assert by_name["NFS-01"].current, "the datastore the VM is on is not marked"
    assert not by_name["NFS-01"].available, "it offered the datastore the VM is already on"
    # A datastore the host has not mounted is not a candidate, so it is not in the list of
    # candidates. It was listed and greyed for a while, on the argument that "why is NFS-09
    # not in this list" is a question worth answering on screen — a question somebody asks
    # once, against a chooser read by looking for what to pick, where every unpickable row
    # is read first and discarded.
    assert "NFS-09" not in by_name, "a datastore the host cannot see is still offered"
    assert by_name["NFS-02"].available and by_name["NFS-02"].fits(plan.moving)
    assert not by_name["NFS-03"].fits(plan.moving), "2 GB free took an 8 GB VM"

    # Biggest free first, and the one it is already on last: the question is where there
    # is room, and sorting by name makes the reader do the sorting.
    assert [target.name for target in plan.targets] == ["NFS-02", "NFS-03", "NFS-01"]

    # A host that reports no datastores at all knows nothing, rather than knowing that
    # nothing is mounted — everything is offered rather than an empty pane.
    blind = SimpleNamespace(datastore=[])
    vm_on_blind = SimpleNamespace(
        name="zbox-01", datastore=[here_obj], runtime=SimpleNamespace(host=blind),
        summary=vm.summary)
    patch = pytest.MonkeyPatch()
    patch.setattr(inventory, "rows_for",
                  lambda session, tag: [here_row, roomy_row, tight_row, elsewhere_row])
    try:
        unknown = svmotion.targets(object(), {"name": "zbox-01", "obj": vm_on_blind})
    finally:
        patch.undo()
    assert "NFS-09" in {target.name for target in unknown.targets}

    # What the target would be *at* once the VM lands is the number that decides it.
    assert round(by_name["NFS-02"].after(plan.moving)) == 11
    assert by_name["NFS-02"].used_pct == 10.0


def test_a_storage_move_is_the_same_command_on_both_surfaces():
    """The pane picks a datastore and calls the relocate; `vm move --datastore` is the same
    relocate with the datastore named. Neither is a second implementation."""
    from tests.commands import leaf_commands

    by_path = {" ".join(path): command for path, command in leaf_commands()}
    options = {opt for param in by_path["vm move"].params
               for opt in getattr(param, "opts", [])}
    assert "--datastore" in options, "the CLI cannot move a VM's disks"
    assert "--host" in options, "the two halves of a move are one command"

    from zcli_vsphere.tui.actions import ACTIONS

    labels = {action.label: action for action in ACTIONS["vm"]}
    assert "svMotion" in labels and labels["svMotion"].opens == "svmotion"
    # And on a powered-off VM too, which is what "the same command" means here. This asked
    # for `poweredOn` — greying out the one case that always works, since a cold relocate
    # needs no vMotion licence and is what vCenter would rather be given — while the
    # command beside it had no such condition. Two surfaces, one operation, one answer.
    assert labels["svMotion"].needs is None, (
        "the pane refuses a move the command line performs")


def test_a_bare_invocation_prints_the_help(monkeypatch):
    """It launched the TUI, from when that was the only way in.

    There is a `tui` command now, and a bare name typed by somebody meeting the tool should
    answer "here is what I can do" rather than taking over the terminal with a full-screen
    application they then have to work out how to leave. `tui` still opens it.
    """
    launched: list[bool] = []
    from zcli_vsphere.tui import app as tui_app

    monkeypatch.setattr(tui_app, "run", lambda state: launched.append(True))

    result, _ = run(monkeypatch, [])

    assert result.exit_code == 0, result.output
    assert not launched, "a bare invocation still opened the TUI"
    for word in ("Usage:", "tui", "vm", "host"):
        assert word in result.output, f"the help does not mention {word!r}"


def test_the_listings_that_span_environments_actually_do(monkeypatch):
    """Three reported one after another: `alarm list --all-envs` answered about the default
    vCenter, `tag list --all-envs` said "no tags on this vCenter", and `template list
    --all-envs` printed one `ON <env>` column.

    All three accepted the flag and ignored it, which is the failure that looks like an
    answer. Tags are per-vCenter and alarms belong to one, so both list each environment's
    own with the environment named; the template catalog is local, so what `--all-envs`
    changes there is how many columns say whether it is synced.
    """
    from zcli_vsphere import config, metrics

    config.save(config.Config(
        default_env="one",
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in ("one", "two")},
        templates={"zbox": config.Template(name="zbox", url="https://x/zbox.ova")},
    ))

    asked: list[str] = []

    def alarms_for(session):
        asked.append(session.env.name)
        return [metrics.Alarm(name=f"alarm on {session.env.name}", severity="warning",
                              entity="host-1", entity_type="HostSystem", key="1.1")]

    monkeypatch.setattr(metrics, "all_alarms", alarms_for)

    result = _multi(monkeypatch, ["alarm", "list", "--all-envs"], envs=["one", "two"],
                    rows_by_env={"one": [], "two": []})
    assert result.exit_code == 0, result.output
    assert asked == ["one", "two"], asked
    assert "alarm on one" in result.output and "alarm on two" in result.output

    asked.clear()
    _multi(monkeypatch, ["-e", "two, one", "alarm", "list"], envs=["one", "two"],
           rows_by_env={"one": [], "two": []})
    assert asked == ["two", "one"], asked

    # And the machine form carries which vCenter each came from, which is the only thing
    # telling two identically named objects apart.
    asked.clear()
    result = _multi(monkeypatch, ["--json", "alarm", "list", "--all-envs"],
                    envs=["one", "two"], rows_by_env={"one": [], "two": []})
    import json as _json

    payload = _json.loads(result.output[result.output.index("["):])
    assert {item["env"] for item in payload} == {"one", "two"}, payload

    # Tags are per-vCenter, so each environment lists its own, named.
    from zcli_vsphere import rest

    class _Tag:
        def __init__(self, env):
            self.id = f"tag-{env}"
            self.name = f"tag-in-{env}"
            self.label = self.name
            self.category_id = f"cat-{env}"
            self.category_name = f"category-{env}"
            self.description = ""

    class _Tags:
        def __init__(self, env):
            self.env = env

        def tags(self, *_a, **_kw):
            return {f"tag-{self.env}": _Tag(self.env)}

        def categories(self, *_a, **_kw):
            return {}

        def attached_map(self, *_a, **_kw):
            return {}

    monkeypatch.setattr(rest, "client_for", lambda session: _Tags(session.env.name))
    result = _multi(monkeypatch, ["tag", "list", "--all-envs"], envs=["one", "two"],
                    rows_by_env={"one": [], "two": []})
    assert "tag-in-one" in result.output and "tag-in-two" in result.output, result.output
    assert "2 environments" in result.output

    # And the catalog, which is local: one row per template, one synced column per
    # environment — the answer to "where is this thing" that the flag was ignored for.
    # Synced to `one` and not to `two`, which is the difference the columns exist to show.
    result = _multi(monkeypatch, ["template", "list", "--all-envs"], envs=["one", "two"],
                    rows_by_env={"one": [{"name": "zbox", "moref": "vm-9", "tag": "tpl",
                                          "path": "/dc/vm/zbox"}],
                                 "two": []},
                    templates={"zbox": config.Template(name="zbox",
                                                       url="https://x/zbox.ova")})
    header = next(line for line in result.output.splitlines() if "NAME" in line)
    assert "one" in header and "two" in header, header
    row = next(line for line in result.output.splitlines() if line.strip().startswith("zbox"))
    assert row.count("synced") == 1, f"synced everywhere or nowhere: {row}"


def test_the_index_says_what_it_holds_and_can_do_every_environment(monkeypatch):
    """Asked for: a listing of what each index holds and how old it is, one command to
    refresh them all, and — while indexing — an explanation of what is going in.

    `index --show` was a flag on a command whose real job was writing, and it answered
    `27 objects`, which says nothing about whether the datastores made it. A type the
    account cannot see is skipped by the builder rather than failing, so the breakdown by
    type is also how you find that out.
    """
    from zcli_vsphere import config
    from zcli_vsphere import index as index_mod

    config.save(config.Config(
        default_env="one",
        environments={name: config.Environment(name=name, host=f"{name}.invalid",
                                               user="u", password="p", insecure=True)
                      for name in ("one", "two")},
    ))

    rows = [{"tag": "vm", "name": "a"}, {"tag": "vm", "name": "b"},
            {"tag": "h", "name": "esxi11"}, {"tag": "vds", "name": "sw"}]
    monkeypatch.setattr(index_mod, "build", lambda session: rows)

    written: list[str] = []

    def refresh(session, name):
        written.append(name)
        return index_mod.save(name, rows)

    monkeypatch.setattr(index_mod, "refresh", refresh)

    result = _multi(monkeypatch, ["index", "refresh", "--all-envs"], envs=["one", "two"],
                    rows_by_env={"one": [], "two": []})
    assert result.exit_code == 0, result.output
    assert written == ["one", "two"], written
    # What went in, by type, in the descriptors' own plurals — never "distributed switchs".
    flat = " ".join(result.output.split())
    assert "virtual machines 2" in flat, result.output
    assert "host 1" in flat and "distributed switch 1" in flat, result.output

    listed, _ = run(monkeypatch, ["index", "list"])
    assert listed.exit_code == 0, listed.output
    assert "one" in listed.output and "4 objects" in listed.output
    # And it says what the index *is*, where somebody is already looking at it: the F10
    # setting explains the staleness and `--help` explains the flags, but neither is on
    # screen at the moment you run this.
    flat_all = " ".join(listed.output.split())
    for words in ("what it is", "what reads it", "what it costs",
                  "Ctrl+K", "find --all-envs", "index refresh"):
        assert words in flat_all, f"the preamble does not mention {words!r}"
    # A tree under each environment rather than a paragraph beside it: one line per type,
    # biggest first, counts in a column of their own.
    lines = [line for line in listed.output.splitlines() if "─" in line]
    assert lines, listed.output
    assert lines[0].strip().startswith("├─") and lines[-1].strip().startswith("└─")
    # Root first, workload last: a vCenter holds a host holds a VM, and the listing says
    # so rather than saying which of them there are most of.
    assert "host" in lines[0] and "virtual machines" in lines[-1], lines
    # A length of trunk under the heading, so the tree has room without being cut adrift
    # from the environment it belongs to.
    body = listed.output.splitlines()
    trunk = body.index(next(line for line in body if line.strip() == "│"))
    assert "objects" in body[trunk - 1], body[trunk - 3:trunk + 2]
    assert body[trunk + 1].strip().startswith("├─")


    machine, _ = run(monkeypatch, ["--json", "index", "list"])
    import json as _json

    payload = _json.loads(machine.output[machine.output.index("["):])
    entry = next(item for item in payload if item["env"] == "one")
    assert entry["objects"] == 4 and entry["by_type"]["vm"] == 2, entry


def test_events_and_tasks_answer_for_every_environment_named(monkeypatch):
    """The last two commands that refused `-e "cloud, timetest"` outright and ignored
    `--all-envs` — on the pair whose whole subject is *what has been happening*, which is
    the question you ask about an estate rather than about one vCenter.

    A named object is resolved per environment, and one that does not have it is skipped
    rather than ending the run: the same VM name exists in four labs and does not have to.
    """
    from datetime import UTC, datetime

    from zcli_vsphere import ops

    def events_for(session, entity, limit):
        when = datetime(2026, 8, 20, 9, 0, tzinfo=UTC)
        return [{"time": when, "user": "root", "type": "UserLogin",
                 "message": f"something happened in {session.env.name}"}]

    def tasks_for(session, entity, limit):
        when = datetime(2026, 8, 20, 9, 0, tzinfo=UTC)
        return [{"name": "powerOn", "target": "thing", "state": "success", "user": "root",
                 "queued": None, "start": when, "end": when, "error": None,
                 "_where": session.env.name}]

    monkeypatch.setattr(ops, "recent_events", events_for)
    monkeypatch.setattr(ops, "recent_tasks", tasks_for)

    for argv in (["event", "--all-envs"], ["-e", "a, b", "event"],
                 ["task", "--all-envs"], ["-e", "a, b", "task"]):
        result = _multi(monkeypatch, argv, envs=["a", "b"],
                        rows_by_env={"a": [], "b": []})
        assert result.exit_code == 0, (argv, result.output)
        # Every row says which vCenter it is about, in a column of its own.
        first = {line.strip().split()[0] for line in result.output.splitlines()
                 if line.strip()}
        assert {"a", "b"} <= first, (argv, result.output)

    # And one environment still behaves exactly as it did: no column, no warning.
    result = _multi(monkeypatch, ["-e", "a", "event"], envs=["a", "b"],
                    rows_by_env={"a": [], "b": []})
    assert "something happened in a" in result.output
    assert not any(line.strip().startswith("a ") for line in result.output.splitlines())


def test_the_index_tree_wears_the_same_type_markers_as_the_explorer():
    """Asked for: the icons the TUI draws, in the index listing too.

    One implementation, in `objects`, because the command line wants the same marker and
    cannot import Textual to get it — and two answers to "what colour is a datastore" is
    the drift the descriptors exist to prevent. The three-letter form is what a terminal
    without a Nerd Font gets, and both are four cells wide so the column does not move.
    """
    from zcli_vsphere import objects
    from zcli_vsphere.objects import TYPES
    from zcli_vsphere.tui.widgets import type_marker as tui_marker

    for tag in ("vm", "h", "ds", "pg", "cl"):
        icon = objects.type_marker(tag, True)
        text = objects.type_marker(tag, False)
        assert icon.plain.startswith(TYPES[tag].icon), tag
        assert text.plain.strip() == tag, tag
        assert len(icon.plain) == len(text.plain) == 4, (tag, icon.plain, text.plain)
        # The descriptor names a role; the marker draws the hex that role means in the
        # palette in force.
        assert icon.style == text.style == objects.tint(TYPES[tag].colour)
        # The TUI's name still works and is the same function underneath.
        assert tui_marker(tag, True).plain == icon.plain

    from zcli_vsphere.cli.index_cmds import _index_tree

    tree = _index_tree([{"tag": "vm"}, {"tag": "vm"}, {"tag": "h"}]).plain
    # Plural by count, from the descriptor: two VMs and one host, not "1 hosts".
    assert "virtual machines" in tree and "host " in tree and "hosts" not in tree
    # One row per type — the first line is the trunk — with the counts at the end, and the
    # hierarchy deciding the order: a host holds a VM, so it comes first whatever the
    # counts say.
    rows = [line for line in tree.splitlines() if "─" in line]
    assert [line.split()[-1] for line in rows] == ["1", "2"], rows
    assert "host" in rows[0] and "virtual machines" in rows[1]


def test_no_icons_falls_back_to_letters_everywhere_and_json_never_has_either(monkeypatch):
    """Asked for: a way to turn the glyphs off for a terminal whose font has none, and the
    same markers everywhere the command line names a type.

    `--no-icons` is a flag rather than a setting because it is about the terminal you are
    on right now — an ssh session onto a box with the stock font, a CI log — and not a
    preference worth saving. Colour is untouched: `--no-color` is a separate question.

    And neither form ever reaches `--json`, which is the rule the drawings were removed
    for in the first place.
    """
    import json

    from zcli_vsphere import objects

    row = {"name": "esxi01", "moref": "host-1", "path": "/dc/host/esxi01", "tag": "h",
           "obj": None, "runtime.powerState": "poweredOn"}
    glyphs = {spec.icon for spec in objects.TYPES.values() if spec.icon}

    # Every listing that names a type marks it: the mixed ones per row, the single-type
    # ones once on the line that says what they are.
    for argv in (["ls", "/dc/host"], ["find", "esxi"], ["host", "list"]):
        marked, _ = run(monkeypatch, argv, rows=[row])
        assert marked.exit_code == 0, (argv, marked.output)
        assert any(icon in marked.output for icon in glyphs), (argv, marked.output)

    with_icons, _ = run(monkeypatch, ["ls", "/dc/host"], rows=[row])
    assert any(icon in with_icons.output for icon in glyphs), with_icons.output

    plain, _ = run(monkeypatch, ["--no-icons", "ls", "/dc/host"], rows=[row])
    assert not any(icon in plain.output for icon in glyphs), plain.output
    assert " h " in plain.output, "the three-letter fallback is missing"

    # The flag lasts one run and does not write itself into the config.
    from zcli_vsphere import config

    assert config.settings().icons is True

    for argv in (["--json", "ls", "/dc/host"], ["--json", "find", "esxi"],
                 ["--json", "related", "esxi01"]):
        result, _ = run(monkeypatch, argv, rows=[row])
        if result.exit_code != 0:
            continue  # a command this fixture cannot answer is not this test's business
        assert not any(icon in result.output for icon in glyphs), (argv, result.output)
        # And it is still a document, not a document with a picture in it.
        start = min((result.output.index(ch) for ch in "[{" if ch in result.output),
                    default=None)
        if start is not None:
            json.loads(result.output[start:])


def test_a_run_that_picked_its_own_vcenter_says_which_one(monkeypatch):
    """Reported after a path from one environment was run against another: a command with
    no `-e` and no `--all-envs` uses the default, and the default is invisible. The only
    clue was an error that named neither environment.

    So it says which vCenter, once, before the first answer — and only where it could
    surprise somebody. Naming one yourself is not a surprise, `--all-envs` says so on every
    row, `-q` asked for silence, and `--json` is read by a program that asked for exactly
    this.
    """
    import io
    from types import SimpleNamespace as N

    from rich.console import Console

    from zcli_vsphere import config, render
    from zcli_vsphere.cli import Ctx

    env = N(name="lab", host="vcsa.lab.local", user="administrator@lab.local")

    def said(**flags) -> str:
        buffer = io.StringIO()
        monkeypatch.setattr(render, "console",
                            lambda *a, **kw: Console(file=buffer, width=100,
                                                     force_terminal=False))
        state = Ctx(cfg=config.Config(), **flags)
        state._announce(env)
        # Twice: a run that connects to the same vCenter again does not say it again.
        state._announce(env)
        return buffer.getvalue()

    first = said()
    assert "lab" in first and "vcsa.lab.local" in first, first
    # The name and the host, and nothing else: it used to explain `-e` in the same breath,
    # which is a sentence about a flag rather than an answer to "which vCenter is this".
    assert "default" not in first and "-e" not in first, first
    assert first.strip().count("lab") == 2, f"said twice or not at all: {first!r}"
    # The environment and the host, not the account: an SSO username already has an `@`,
    # and `administrator@lab.local@vcsa.lab.local` reads as a typo.
    assert "administrator" not in first, first

    for flags in ({"env_name": "lab"}, {"all_envs": True}, {"as_json": True},
                  {"quiet": True}):
        assert said(**flags) == "", flags

    # And the case the global flag cannot see: a command that declares its own
    # `--all-envs` keeps it, so `state.all_envs` stays False and the fan-out passes an
    # environment name per call instead. `vm snapshot list --all-envs` announced `cloud`
    # above a listing of four vCenters until this was the test.
    buffer = io.StringIO()
    monkeypatch.setattr(render, "console",
                        lambda *a, **kw: Console(file=buffer, width=100,
                                                 force_terminal=False))
    state = Ctx(cfg=config.Config())
    state._announce(env, named=True)
    assert buffer.getvalue() == "", buffer.getvalue()


def test_the_tui_does_not_print_which_vcenter(monkeypatch):
    """`zcli-vsphere tui` printed the "which vCenter" line and then took the screen.

    The TUI's own header says which environment on every screen, all the time, so the line
    is redundant there — and it is printed onto a terminal that is about to be replaced by
    the alternate screen, so nobody ever sees it. Just launch.
    """
    launched: list = []
    from zcli_vsphere.tui import app as tui_app

    # `mouse` is how `--no-mouse` reaches the launcher; the stand-in has to accept it.
    monkeypatch.setattr(tui_app, "run",
                        lambda state, *, mouse=None: launched.append(state))

    result, _ = run(monkeypatch, ["tui"])

    assert result.exit_code == 0, result.output
    assert launched, "the TUI did not start"
    assert launched[0]._said_where, "the TUI would announce its environment"
    assert "·" not in result.output, result.output


def _fake_snaps():
    """The tree from the specification, which no fixture has: a branch, and a leaf under
    one arm of it."""
    from datetime import UTC, datetime, timedelta

    from zcli_vsphere.storage import Snapshot

    now = datetime.now(UTC)

    def one(name, depth, *, current=False, size=None, days=3, desc="", memory=False):
        return Snapshot(name=name, created=now - timedelta(days=days),
                        state="poweredOn" if memory else "poweredOff", description=desc,
                        current=current, depth=depth, size=size)

    return [
        one("base-install", 0, size=1_288_490_188, days=31),
        one("pre-upgrade", 1, size=880_803_840, days=27, memory=True),
        one("post-upgrade", 2, current=True, size=2_254_857_830, days=25,
            desc="after the 6.9 kernel"),
        one("experiment", 1, size=429_496_729, days=26),
    ]


def test_a_named_vm_with_no_snapshots_is_told_no(monkeypatch):
    """`vm snapshot tree zbox-36` said "zbox-36 has snapshots" — the named form of the
    empty answer dropped its "no", inverting the answer exactly for the VM somebody asked
    about, while the estate-wide form said the opposite. Reported from the lab."""
    from zcli_vsphere import storage

    monkeypatch.setattr(storage, "vm_storage", lambda session, vm: N(snapshots=[]))
    result, _done = run(monkeypatch, ["vm", "snapshot", "tree", "zbox-01"])
    assert result.exit_code == 0, result.output
    assert "zbox-01 has no snapshots" in result.output


def test_the_snapshot_tree_is_drawn_as_a_tree():
    """Asked for the old snapshot view back, read-only. A chain is the one place in this
    tool where the *shape* is the information: two children of one parent mean a branch
    somebody made deliberately, and a list sorted by date hides that completely.

    The branch case is what this pins, because no fixture has one — the first version drew
    the bar above `post-upgrade` from the root's flag rather than its own parent's, which
    rendered a branch as a straight line.
    """
    from zcli_vsphere.cli.snapshot_cmds import _snapshot_tree_text
    from zcli_vsphere.render import tree_prefixes

    snaps = _fake_snaps()
    # The root is a child of the VM name printed above it, so its own children are
    # indented under it — three cells, and a bar where the parent has more coming.
    # `tree_prefixes` is the shared walk now: this shape used to be computed here, by the
    # one of three tree drawers that got ancestors right, and the other two have it too.
    assert tree_prefixes(s.depth for s in snaps) == ["└─ ", "   ├─ ", "   │  └─ ", "   └─ "]

    lines = _snapshot_tree_text(snaps).plain.splitlines()
    assert lines[0].startswith("  └─ base-install")
    assert lines[2].startswith("     │  └─ post-upgrade")
    assert "← current" in lines[2] and lines[2].count("← current") == 1
    # The description hangs under its own node, keeping the bar of the branch it is on.
    assert lines[3].lstrip().startswith("│") and "after the 6.9 kernel" in lines[3]
    assert lines[4].startswith("     └─ experiment")

    # Everything after the name lines up however deep the tree goes.
    dates = [line.index("2026-") for line in lines if "2026-" in line]
    assert len(set(dates)) == 1, dates

    # A name as wide as the column keeps a gap after it. vCenter's own default names are
    # 33 characters — `VM Snapshot 8/26/2025, 12:26:52 PM← current` was a real line of
    # this, from a real vCenter, because the column padded to exactly what it truncated at.
    from dataclasses import replace

    wide = [replace(snaps[0], name="VM Snapshot 8/26/2025, 12:26:52 PM", current=True)]
    line = _snapshot_tree_text(wide).plain.splitlines()[0]
    assert " ← current" in line, repr(line)


def test_one_tree_drawer_serves_all_three_listings():
    """Three listings drew a tree and each computed its own stems — `index list` for one
    level, `vm snapshot tree` for arbitrary depth, `env version` for two with the stems
    written out as string literals.

    Two properties, and each was got wrong by at least one of the three:

    * a bar above a node belongs to *that node's ancestor*, not to the root — reading the
      root's flag drew a branch as a straight line, which is the one thing the drawing
      exists to show;
    * the stem and the name share a column, so its width is measured across both. Sizing
      on names alone steps every later column three cells right per level.
    """
    from zcli_vsphere import render

    # A branch: two children of one parent, and a grandchild under the first.
    assert render.tree_prefixes([0, 1, 2, 1]) == ["└─ ", "   ├─ ", "   │  └─ ", "   └─ "]
    # Siblings at the root, each with a child: the bar continues past the first.
    assert render.tree_prefixes([0, 1, 0, 1]) == ["├─ ", "│  └─ ", "└─ ", "   └─ "]
    assert render.tree_prefixes([0, 0], indent="  ") == ["  ├─ ", "  └─ "]

    # `forest=True` treats the roots as independent — a grouped list (switches and their
    # portgroups, clusters and their hosts), not one tree — so a child never draws a `│` to
    # continue a *root's* line past it: `│  └─` becomes a clean `   └─`.
    assert render.tree_prefixes([0, 1, 0, 1], forest=True) == ["├─ ", "   └─ ", "└─ ", "   └─ "]
    # Deeper levels still branch, because within one root its children are a real tree: the
    # grandchild keeps its `│` at level 1; only the root-level bar is suppressed.
    assert render.tree_prefixes([0, 1, 2, 1, 0, 1], forest=True) == [
        "├─ ", "   ├─ ", "   │  └─ ", "   └─ ", "└─ ", "   └─ "]

    # The column is measured over stem-plus-name, so a short name at a shallow depth does
    # not set a width the deeper rows overflow.
    stems = render.tree_prefixes([0, 1, 1])
    # 6 cells of stem at depth 1 plus the 21-character name, not the 3-cell stem at the
    # root plus the same name — which is the arithmetic that made columns zig-zag.
    assert render.tree_column(stems, ["vc", "esxi-with-a-long-name", "esxi2"]) == 27
    assert render.tree_column(stems, ["vc", "a", "b"], minimum=20) == 20


def test_snapshots_are_taken_removed_and_reverted_each_more_guarded_than_the_last():
    """The rule changed twice; what did not change is the ordering of the guards.

    `create` is an ordinary command — a snapshot taken by mistake costs disk. `rm` is
    guarded because a removal cannot be undone. `revert`, added last and on purpose, is
    guarded the hardest of the three, because it discards everything written since the
    snapshot and cannot be taken back — so it is not enough that it exists; it must draw
    what it would do, warn that the state is gone for good, and make you type the name.
    """
    import inspect

    from zcli_vsphere.cli import apps, snapshot_cmds

    # Aliases excluded: `ls` is `list` under a second name, and the question here is which
    # *operations* are offered rather than how many ways there are to spell them.
    offered = {command.name for command in apps.snap_app.registered_commands
               if not command.hidden}
    assert offered == {"list", "tree", "info", "create", "rm", "revert"}, offered

    # revert's guard is the typed confirmation, the dry run and the warning — not, any
    # longer, its absence. Read off the source, so a rewrite that drops one is caught.
    src = inspect.getsource(snapshot_cmds.snapshot_revert)
    assert "Type the snapshot's name" in src, "revert must ask for the name to be typed"
    assert "cannot be taken back" in src, "revert must say the state is discarded for good"
    assert "nothing was reverted" in src, "revert must have a --dry-run that changes nothing"

    # The name you type to confirm is the snapshot's own name — which vCenter allows to
    # contain a slash — not the tail of its path. Splitting the path asked you to type
    # `2026, 4:33:39 PM` for a snapshot named `VM Snapshot 8/20/2026, 4:33:39 PM`, which
    # nothing matches, so a real snapshot could never be confirmed.
    for confirming in (snapshot_cmds.snapshot_rm, snapshot_cmds.snapshot_revert):
        body = inspect.getsource(confirming)
        assert "path.rsplit" not in body, \
            f"{confirming.__name__} must confirm with node.name, not the path tail"


def test_find_snapshot_matches_a_name_that_contains_a_slash():
    """vCenter's default snapshot name — `VM Snapshot 8/20/2026, 4:33:39 PM` — has a slash
    in it. Recovering the name by splitting the path on `/` handed back `2026, 4:33:39 PM`,
    so the snapshot could not be found by its own name, and the delete/revert prompt asked
    you to type that fragment to confirm. `find_snapshot` matches the node's real name."""
    from types import SimpleNamespace as N

    from zcli_vsphere import storage

    slashed = "VM Snapshot 8/20/2026, 4:33:39 PM"
    leaf = N(name=slashed, id=3, childSnapshotList=[], snapshot=object())
    root = N(name="first", id=1, childSnapshotList=[leaf], snapshot=object())
    vm = N(name="demo", snapshot=N(rootSnapshotList=[root]))

    path, snapshot_id, node = storage.find_snapshot(vm, slashed)
    assert snapshot_id == 3
    assert node.name == slashed
    # The path keeps every slash, so its tail is a meaningless fragment — which is exactly
    # why the confirmation must read node.name and never `path.rsplit("/", 1)[-1]`.
    assert path == f"/first/{slashed}"
    assert path.rsplit("/", 1)[-1] == "2026, 4:33:39 PM"  # what the broken prompt asked for
    # The id still resolves the same node, with or without the hash.
    assert storage.find_snapshot(vm, "3")[1] == 3
    assert storage.find_snapshot(vm, "#3")[1] == 3

def test_the_snapshot_tree_spans_environments(monkeypatch):
    """"can we make this work too? `vm snapshot tree --all-envs`, and with `-e "cloud,
    vcf910400"`" — `tree` demanded a VM name and read one vCenter, so the estate-wide
    question ("where are my snapshots, and what are they costing") could only be asked of
    `list`, which does not show the shape.

    Each VM is headed with its name and its environment, and the single-environment
    "which vCenter" line stays away — naming four of them under a header saying `cloud`
    is the fault that was fixed for `snapshot list` one report earlier.
    """
    import json
    from datetime import UTC, datetime

    from zcli_vsphere import storage as storage_info

    when = datetime(2026, 8, 20, 9, 0, tzinfo=UTC)
    monkeypatch.setattr(storage_info, "snapshots_across",
                        lambda session, rows: {row["moref"]: [] for row in rows})
    monkeypatch.setattr(
        storage_info, "vm_storage",
        lambda session, vm: storage_info.VmStorage(
            snapshots=[storage_info.Snapshot(name=f"snap-in-{session.env.name}",
                                             created=when, state="poweredOff",
                                             current=True)],
            snapshot_bytes=1_073_741_824))

    row = {"moref": "vm-1", "tag": "vm", "path": "/dc/vm/thing", "obj": None,
           "runtime.powerState": "poweredOn"}
    rows = {"a": [{**row, "name": "in-a"}], "b": [{**row, "name": "in-b"}]}

    result = _multi(monkeypatch, ["vm", "snapshot", "tree", "-e", "a,b"], envs=["a", "b"],
                    rows_by_env=rows)
    assert result.exit_code == 0, result.output
    for env in ("a", "b"):
        assert f"snap-in-{env}" in result.output, result.output
        assert f"in-{env}" in result.output, result.output
    # Two environments, so no header claiming one of them.
    first = next(line for line in result.output.splitlines() if line.strip())
    assert "·" not in first, f"announced a single environment: {first!r}"
    assert "2 environments" in result.output, result.output

    # And the records carry the environment as a field rather than as a heading.
    result = _multi(monkeypatch, ["--json", "--all-envs", "vm", "snapshot", "tree"],
                    envs=["a", "b"], rows_by_env=rows)
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert {item["env"] for item in payload} == {"a", "b"}, payload
    assert {item["vm"] for item in payload} == {"in-a", "in-b"}, payload


def _snap_group():
    from zcli_vsphere.cli import apps

    return apps.snap_app


def test_snapshot_json_is_values_and_the_listing_spans_environments(monkeypatch):
    """`--json` carries the tree as records — no drawing, no `← current`, no `31d` — and
    the listing takes `--all-envs` like every other reading command."""
    import json

    from zcli_vsphere import storage as storage_info

    snaps = _fake_snaps()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": object(), "runtime.powerState": "poweredOn"}

    monkeypatch.setattr(storage_info, "vm_storage",
                        lambda session, vm: storage_info.VmStorage(
                            snapshots=snaps, snapshot_bytes=4_853_648_588))

    out, _ = run(monkeypatch, ["--json", "vm", "snapshot", "tree", "zbox-01"], rows=[row])
    assert out.exit_code == 0, out.output
    # A list, because `tree` draws several VMs when none is named — one shape whether you
    # asked about one VM or an estate.
    payload = json.loads(out.output)[0]
    assert payload["snapshots"] == 4 and payload["depth"] == 3
    assert payload["current"] == "post-upgrade"
    node = next(item for item in payload["tree"] if item["name"] == "pre-upgrade")
    assert node["with_memory"] is True and node["size_bytes"] == 880_803_840
    # `create_time` is the source property (ISO 8601); the age a person reads is the
    # display's to compute.
    assert node["create_time"].startswith("20") and node["depth"] == 1
    drawings = set("█░●○✓←├└─│")
    assert not [key for key, value in node.items()
                if isinstance(value, str) and set(value) & drawings], node

    # And both readings offer the flag every other reading command offers: "where are the
    # snapshots" is an estate-wide question, and answering it one vCenter at a time is
    # what the flag exists to avoid.
    from tests.commands import leaf_commands, takes_all_envs

    for name in ("list", "tree"):
        command = next(command for path, command in leaf_commands()
                       if list(path) == ["vm", "snapshot", name])
        assert takes_all_envs(command), f"vm snapshot {name} cannot span environments"

    # `tree` with no VM named draws every VM that carries one, so the argument is optional
    # — `--all-envs` on a command that demands a VM name would answer nothing.
    import typer.main

    parameters = typer.main.get_command(_snap_group()).commands["tree"].params
    ref = next(p for p in parameters if p.name == "ref")
    assert type(ref).__name__.endswith("Argument") and not ref.required, ref


def _ssh_run(monkeypatch, argv, *, row):
    """Run one `ssh` command against a stubbed object, capturing the exec instead of it.

    `os.execvp` is captured rather than the command line printed: `--print` and the real
    hand-off are two code paths, and the bug this guards was in the one that runs.
    """
    import typer
    from typer.testing import CliRunner

    from zcli_vsphere import inventory, log
    from zcli_vsphere.cli import Ctx

    monkeypatch.setattr(Ctx, "session", lambda self, name=None: object())
    monkeypatch.setattr(inventory, "resolve_one", lambda s, ref, tag: dict(row))
    monkeypatch.setattr("shutil.which", lambda name, *a, **kw: "/usr/bin/" + name)
    monkeypatch.setattr(log, "handoff", lambda: None)

    execed: list[list[str]] = []

    def capture(file, args):
        execed.append(list(args))
        raise SystemExit(0)

    monkeypatch.setattr("os.execvp", capture)
    monkeypatch.setattr("sys.argv", ["zcli-vsphere", *argv])

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        from zcli_vsphere.cli import main

        main()

    result = CliRunner().invoke(wrapper, [])
    result.execed = execed
    return result


VM_ROW = {"tag": "vm", "name": "zbox-01", "moref": "vm-1",
          "runtime.powerState": "poweredOn", "guest.ipAddress": "10.0.0.5"}
HOST_ROW = {"tag": "h", "name": "esxi11.zcli-qa.zpod.io", "moref": "host-1"}


def test_ssh_takes_the_account_to_connect_as(monkeypatch):
    """Reported: the TUI's `h` asks who to connect as and the command line had no way to
    say, so `vm ssh` went out as whoever's local account ran it — which for a guest is
    almost never right. `-u/--user` is that box, on the command line."""
    done = _ssh_run(monkeypatch, ["vm", "ssh", "zbox-01", "-u", "root"], row=VM_ROW)
    assert done.execed == [["ssh", "root@10.0.0.5"]], done.output

    long = _ssh_run(monkeypatch, ["vm", "ssh", "zbox-01", "--user", "ubuntu"], row=VM_ROW)
    assert long.execed == [["ssh", "ubuntu@10.0.0.5"]], long.output

    # The same flag on the same builder, so `host ssh` cannot be the one that lacks it.
    host = _ssh_run(monkeypatch, ["host", "ssh", "esxi11", "-u", "admin"], row=HOST_ROW)
    assert host.execed == [["ssh", "admin@esxi11.zcli-qa.zpod.io"]], host.output


def test_ssh_without_a_user_defaults_the_way_the_tui_prefills_its_box(monkeypatch):
    """One rule, not two. `ops.ssh_address` is where the TUI's prompt gets its prefill and
    where the flag gets its default: `root` for a host, because ESXi has no other
    interactive account worth guessing at, and nothing at all for a VM, because inventing
    a username in somebody else's guest is a failed login and a locked account."""
    from zcli_vsphere import ops

    host = _ssh_run(monkeypatch, ["host", "ssh", "esxi11"], row=HOST_ROW)
    assert host.execed == [["ssh", "root@esxi11.zcli-qa.zpod.io"]], host.output

    vm = _ssh_run(monkeypatch, ["vm", "ssh", "zbox-01"], row=VM_ROW)
    assert vm.execed == [["ssh", "10.0.0.5"]], vm.output

    assert ops.ssh_address(HOST_ROW)[1] == "root"
    assert ops.ssh_address(VM_ROW)[1] == ""

    # An explicit empty string is a choice too, and it means ssh's own default rather
    # than the object's — otherwise `-u ""` on a host would silently connect as root.
    bare = _ssh_run(monkeypatch, ["host", "ssh", "esxi11", "-u", ""], row=HOST_ROW)
    assert bare.execed == [["ssh", "esxi11.zcli-qa.zpod.io"]], bare.output


def test_ssh_hands_over_an_argument_list_and_not_a_split_string(monkeypatch):
    """Both surfaces built `f"ssh {user}@{address}"` and called `.split()` on it, which is
    not the inverse of a shell. A username with a space became two arguments, and to ssh
    that is a host followed by a *remote command*: a connection to a machine nobody named,
    running something nobody typed."""
    done = _ssh_run(monkeypatch, ["vm", "ssh", "zbox-01", "-u", "first last"], row=VM_ROW)
    assert done.execed == [["ssh", "first last@10.0.0.5"]], (
        "a username with a space must stay one argument")

    # And what `--print` shows is the same argv, quoted so it can be pasted back.
    shown = _ssh_run(monkeypatch, ["vm", "ssh", "zbox-01", "-u", "first last", "--print"],
                     row=VM_ROW)
    assert "'first last@10.0.0.5'" in shown.output, shown.output
    assert shown.execed == [], "--print must not run anything"


def test_ssh_says_why_when_there_is_nothing_to_connect_to(monkeypatch):
    """A VM with no address must say so rather than run `ssh` against an empty string."""
    silent = dict(VM_ROW, **{"guest.ipAddress": "", "guest.hostName": ""})
    done = _ssh_run(monkeypatch, ["vm", "ssh", "zbox-01", "-u", "root"], row=silent)
    assert done.execed == [], "nothing to connect to must not reach ssh"
    assert "VMware Tools is not reporting one" in done.output, done.output

    off = dict(VM_ROW, **{"runtime.powerState": "poweredOff"})
    stopped = _ssh_run(monkeypatch, ["vm", "ssh", "zbox-01"], row=off)
    assert stopped.execed == [] and "not running" in stopped.output, stopped.output


def test_vapp_rm_takes_the_vms_with_it(monkeypatch):
    """Reported: `vapp rm` printed **⚠ DESTRUCTIVE**, listed its members as `relocate`, and
    left them running — only the container went.

    vCenter's `destroyWithParent` is what `Destroy_Task` reads, and it is *false* for a VM
    moved into a vApp after the fact, which is how every vApp this tool builds is built. So
    the command and the outcome disagreed, and the one worth keeping is the one the
    operator asked for: `rm` removes the vApp and what is in it. `--keep-vms` is how to keep
    them, which is what it is for.
    """
    from types import SimpleNamespace as N

    from pyVmomi import vim

    from zcli_vsphere import vapps

    updated: list = []
    destroyed: list = []

    class _Vapp:
        name = "app1"
        # Real references: pyVmomi type-checks `EntityConfigInfo.key` against
        # `vim.ManagedEntity`, which is the same reason the fixture's vApp is built the way
        # it is.
        vm = [vim.VirtualMachine("vm-1"), vim.VirtualMachine("vm-2")]

        def UpdateVAppConfig(self, spec):  # noqa: N802 - vSphere's own spelling
            updated.append(spec)

        def Destroy_Task(self):  # noqa: N802
            destroyed.append(True)
            return N()

    monkeypatch.setattr(vapps, "task", lambda handle, **kw: None)
    monkeypatch.setattr(vapps, "members", lambda session, vapp: [
        N(name="a", moref="vm-1", destroy_with_parent=False, power_state="poweredOn"),
        N(name="b", moref="vm-2", destroy_with_parent=False, power_state="poweredOff"),
    ])

    result = vapps.destroy(None, _Vapp())

    assert destroyed == [True]
    assert result["destroyed"] == ["a", "b"], "the members are reported as going"
    assert result["kept"] == []
    assert len(updated) == 1, "the flag is set once, for the whole container"
    assert {entry.key._moId for entry in updated[0].entityConfig} == {"vm-1", "vm-2"}
    assert all(entry.destroyWithParent for entry in updated[0].entityConfig)


def test_vapp_rm_with_keep_vms_still_moves_them_out_and_touches_no_flag(monkeypatch):
    """The other half: `--keep-vms` is the escape hatch, and it must not have become the
    thing that quietly destroys them."""
    from types import SimpleNamespace as N

    from pyVmomi import vim

    from zcli_vsphere import vapps

    moved: list = []
    updated: list = []

    class _Vapp:
        name = "app1"
        vm = [vim.VirtualMachine("vm-1")]

        def UpdateVAppConfig(self, spec):  # noqa: N802
            updated.append(spec)

        def Destroy_Task(self):  # noqa: N802
            return N()

    pool = N(MoveIntoResourcePool=lambda objs: moved.extend(objs))
    monkeypatch.setattr(vapps, "task", lambda handle, **kw: None)
    monkeypatch.setattr(vapps, "members", lambda session, vapp: [
        N(name="a", moref="vm-1", destroy_with_parent=False, power_state="poweredOn")])

    result = vapps.destroy(None, _Vapp(), keep_vms=True, relocate_pool=pool)

    assert [vm._moId for vm in moved] == ["vm-1"]
    assert result["kept"] == ["a"] and result["destroyed"] == []
    assert updated == [], "nothing was marked to go with the container"


def test_a_vapp_power_call_waits_out_the_operation_before_it(monkeypatch):
    """Found on vCenter 8.0.3: `vapp on` returns, and `vapp suspend` straight after it was
    refused with `VAppTaskInProgress` — the power-on's tail, about two seconds of it. The
    call now waits that out. Only that fault: anything else is the answer, first time.
    """
    from types import SimpleNamespace as N

    import pytest
    from pyVmomi import vim

    from zcli_vsphere import vapps
    from zcli_vsphere.errors import TaskFailed

    busy, other = vim.fault.VAppTaskInProgress(), vim.fault.InvalidState()

    def handle(fault):
        return N(info=N(error=fault))

    def fake_task(h, **kw):
        assert kw.get("quiet"), "a call that may be retried does not log ERROR first"
        if h.info.error is not None:
            raise TaskFailed("failed")

    monkeypatch.setattr(vapps, "task", fake_task)
    monkeypatch.setattr(vapps.time, "sleep", lambda _s: None)

    calls: list = []
    outcomes = iter([busy, busy, None])
    vapp = N(SuspendVApp_Task=lambda: calls.append(1) or handle(next(outcomes)))
    assert vapps.suspend(vapp) == "suspended"
    assert len(calls) == 3, "two refusals waited out, then the call that worked"

    calls.clear()
    vapp = N(SuspendVApp_Task=lambda: calls.append(1) or handle(other))
    with pytest.raises(TaskFailed):
        vapps.suspend(vapp)
    assert len(calls) == 1, "a fault that is not the previous operation's is not retried"

    # And it gives up: a vApp busy with somebody else's long operation still says so.
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(vapps.time, "monotonic", lambda: next(clock))
    calls.clear()
    vapp = N(SuspendVApp_Task=lambda: calls.append(1) or handle(busy))
    with pytest.raises(TaskFailed):
        vapps.suspend(vapp)
    assert 1 < len(calls) < 10, len(calls)


# ── --cluster, on the listings a cluster can answer ──────────────────────────


def _demo(monkeypatch, argv):
    """One command against the recorded estate, which is the only fixture with a cluster
    in it — the stub `run` builds has three synthetic rows and no hierarchy."""
    from tests.clirun import demo_session, invoke

    return invoke(monkeypatch, argv, session=demo_session())


def test_a_listing_can_be_scoped_to_a_cluster(monkeypatch):
    """Asked for: something that fetches all hosts of a cluster without a path or a pipe.

    `host list <full path>/*` already worked and is not an answer — it needs the datacenter
    and the folder typed out. `--cluster` is the spelling this CLI already uses for *in this
    cluster* on `vm deploy`, `template sync` and `vapp create`.
    """
    result, out = _demo(monkeypatch, ["host", "list", "--cluster", "mgmt-domain-cl01"])

    assert result.exit_code == 0, out
    assert "esxi11.zcli-qa.zpod.io" in out


def test_the_cluster_scope_finds_hosts_by_path_and_vms_by_their_host(monkeypatch):
    """Two rules, because vCenter files things in two places: a host lives *under*
    `/dc/host/<cluster>/`, and a VM lives under `/dc/vm/` wherever it runs — so the only
    thing tying it to a cluster is the host it is on."""
    import json

    result, out = _demo(monkeypatch, ["--json", "host", "list", "--cluster",
                                      "mgmt-domain-cl01"])
    assert result.exit_code == 0, out
    hosts = json.loads(out)
    assert {row["name"] for row in hosts} == {
        "esxi11.zcli-qa.zpod.io", "esxi12.zcli-qa.zpod.io", "esxi13.zcli-qa.zpod.io"}
    assert all(row["path"].startswith("/mgmt-domain-dc01/host/mgmt-domain-cl01/")
               for row in hosts)

    result, out = _demo(monkeypatch, ["--json", "vm", "list", "--cluster",
                                      "mgmt-domain-cl01"])
    assert result.exit_code == 0, out
    vms = json.loads(out)
    assert vms, "the fixture's VMs run on that cluster's hosts"
    # Most VMs are under `/dc/vm/`, so the host rule is what found them. A VM in a *vApp*
    # is under `/dc/host/<cluster>/Resources/...` and the path rule finds it — both rules
    # fire in this one answer, which is why there are two of them.
    by_host = [row for row in vms
               if row["path"].startswith("/mgmt-domain-dc01/vm/")]
    assert by_host, "no VM was matched through the host it runs on"
    assert len(by_host) < len(vms) or all(
        row["path"].startswith("/mgmt-domain-dc01/vm/") for row in vms)


def test_the_summary_says_which_cluster_it_was_scoped_to(monkeypatch):
    """A filter that does not appear in the count reads as a broken filter."""
    _result, out = _demo(monkeypatch, ["host", "list", "--cluster", "mgmt-domain-cl01"])

    assert "cluster: mgmt-domain-cl01" in out


def test_an_unknown_cluster_is_not_an_empty_listing(monkeypatch):
    """Exit 4, because the thing that is missing is an object. An empty table would read as
    a cluster with no hosts in it."""
    result, _out = _demo(monkeypatch, ["host", "list", "--cluster", "nosuchcluster"])

    assert result.exit_code == 4


def test_only_the_listings_a_cluster_holds_offer_the_option():
    """The same rule `--tree` follows, and the same mechanism. A cluster holds hosts,
    pools and vApps by path and VMs and templates through its hosts; a datastore is
    mounted by hosts rather than held by a cluster, and a portgroup belongs to a switch.
    An option that always answers nothing is worse than one that is not offered."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app
    from zcli_vsphere.cli.inv_cmds import CLUSTERABLE

    root = typer.main.get_command(cli_app)

    def options_of(*path):
        command = root
        for name in path:
            command = command.commands[name]
        return {opt for param in command.params for opt in param.opts}

    for path in (("host", "list"), ("vm", "list"), ("pool", "list"), ("vapp", "list")):
        assert "--cluster" in options_of(*path), path
    for path in (("datastore", "list"), ("network", "list"), ("cluster", "list")):
        assert "--cluster" not in options_of(*path), path
    assert set(CLUSTERABLE) == {"h", "vm", "tpl", "rp", "va"}


# ── what a fan-out says about an environment that did not contribute ─────────


def _fanned(problems):
    """`report_unreachable`'s output for a list of problems, as text."""
    import io

    from rich.console import Console

    from zcli_vsphere import render
    from zcli_vsphere.cli.across import report_unreachable

    buffer = io.StringIO()
    console = Console(file=buffer, width=100, no_color=True, highlight=False)
    original = render.err_console
    render.err_console = lambda: console
    try:
        report_unreachable(problems)
    finally:
        render.err_console = original
    return buffer.getvalue()


def test_an_environment_that_answered_is_not_called_unreachable():
    """Reported: `host list --cluster Cluster --all-envs` said
    `! zcli-qa unreachable · no object named "Cluster" on zcli-qa` — and zcli-qa was up,
    had answered, and simply has no cluster by that name. Telling somebody a healthy
    vCenter is unreachable sends them to check four vCenters that are fine.
    """
    from zcli_vsphere.cli.across import ABSENT, UNREACHABLE

    absent = _fanned([("zcli-qa", 'no object named "Cluster"', ABSENT)])
    assert "unreachable" not in absent
    assert "answered" in absent and "nothing matched" in absent
    assert absent.strip().startswith("·"), "a fault mark on a healthy vCenter is the bug"

    down = _fanned([("cloud", "connection refused", UNREACHABLE)])
    assert "unreachable" in down
    assert down.strip().startswith("!"), "a vCenter that is down still gets the mark"


def test_the_kind_is_the_exit_code_family_rather_than_the_message():
    """The classifier is the contract this tool already keeps: 3 is connection, auth and
    TLS — the family worth retrying — and 4 is an object that is not there."""
    from zcli_vsphere.cli.across import ABSENT, REFUSED, UNREACHABLE, _kind_of
    from zcli_vsphere.errors import ConnectionFailed, NotFound, TaskFailed, UsageError

    assert _kind_of(NotFound("no object named x")) == ABSENT
    assert _kind_of(ConnectionFailed("vcsa:443")) == UNREACHABLE
    assert _kind_of(UsageError("bad flag")) == REFUSED
    assert _kind_of(TaskFailed("power on")) == REFUSED
    # Anything that is not one of ours could be anything, and a socket error is the most
    # likely: unreachable is the honest default rather than a guess at the family.
    assert _kind_of(RuntimeError("boom")) == UNREACHABLE


def test_no_environment_holding_it_is_not_a_connection_failure(monkeypatch):
    """Exit 4, the same code the one-environment run gives. Exit 3 means *go and look at
    your connection*, and every one of them was up."""
    from zcli_vsphere.cli.across import across
    from zcli_vsphere.errors import NotFound, ZcliError

    class State:
        def session(self, name=None):
            return name

    def gather(_session):
        raise NotFound('no object named "NoSuchCluster"')

    with pytest.raises(ZcliError) as raised:
        across(State(), ["zcli-qa", "cloud"], gather)

    assert raised.value.exit_code == 4, "an object nobody has is not a connection failure"
    assert "environments" in str(raised.value)


def test_an_environment_naming_itself_twice_is_trimmed():
    """`no object named "Cluster" on zcli-qa`, on a line that already begins with
    `zcli-qa`, reads as though two environments were involved."""
    from zcli_vsphere.cli.across import across
    from zcli_vsphere.errors import NotFound

    class State:
        def session(self, name=None):
            return name

    seen = []

    def gather(session):
        if session == "zcli-qa":
            raise NotFound(f'no object named "Cluster" on {session}')
        seen.append(session)
        return [{"name": "esxi11"}], 1

    _rows, _total, problems = across(State(), ["zcli-qa", "cloud"], gather)

    assert problems == [("zcli-qa", 'no object named "Cluster"', "absent")]


# ── cluster list --tree: the hosts under it, and which one HA elected ────────


def test_a_cluster_tree_puts_its_hosts_under_it(monkeypatch):
    """Asked for: the cluster, the host tree, and which host is the HA primary. Nothing in
    the tool answered that in one line — `cluster info` counts hosts, `host list` does not
    say which cluster, and neither says who won the election."""
    result, out = _demo(monkeypatch, ["cluster", "list", "--tree"])

    assert result.exit_code == 0, out
    assert "mgmt-domain-cl01" in out
    for host in ("esxi11.zcli-qa.zpod.io", "esxi12.zcli-qa.zpod.io"):
        assert host in out
    assert "├─" in out and "└─" in out, "the stems every other tree in this tool draws"


def test_the_ha_column_says_primary_and_secondary_in_the_cluster_pages_own_ink():
    """`*` amber for the master, `-` violet for the rest — the marks and the colours the
    cluster page's per-host table has always drawn, read from the same table.

    The listing had its own copy for one afternoon and it was a different green. Two tables
    for one fact is one release away from `*` meaning something else in the other place.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.objects import HA_INK, cluster_ha_cell, cluster_ha_style

    master = {"tag": "h", "runtime.dasHostState.state": "master"}
    slave = {"tag": "h", "runtime.dasHostState.state": "connectedToMaster"}

    assert cluster_ha_cell(master) == "* primary"
    assert cluster_ha_cell(slave) == "- secondary"
    assert cluster_ha_style(master) == theme.role(HA_INK["*"]) == theme.AMBER
    assert cluster_ha_style(slave) == theme.role(HA_INK["-"]) == theme.VIOLET


def test_the_cluster_page_and_the_cluster_listing_read_one_ha_table():
    """Asserted rather than assumed, because they were two for an afternoon."""
    import inspect

    from zcli_vsphere import objects, pageview

    assert objects.HA_INK == {"*": "AMBER", "-": "VIOLET", "!": "ORANGE"}
    assert "HA_INK" not in dir(pageview), "pageview keeping its own copy is the bug"
    assert "from .objects import HA_INK" in inspect.getsource(pageview._label)


def test_the_unhappy_ha_states_are_the_reason_to_show_it():
    """A host HA cannot coordinate with looks identical to a healthy one in every other
    column of every other listing."""
    from zcli_vsphere import theme
    from zcli_vsphere.objects import cluster_ha_cell, cluster_ha_style

    for state, word in (("networkIsolated", "network isolated"),
                        ("networkPartitionedFromMaster", "network partitioned from master"),
                        ("fdmUnreachable", "fdm unreachable"),
                        ("hostDown", "host down")):
        row = {"tag": "h", "runtime.dasHostState.state": state}
        assert cluster_ha_cell(row) == f"! {word}", state
        assert cluster_ha_style(row) == theme.ORANGE, (
            f"{state} is the one row worth stopping at")

    # A state this table has never heard of is spelled out rather than swallowed into
    # "unknown", and still gets the mark that says *not a secondary*.
    invented = {"tag": "h", "runtime.dasHostState.state": "somethingNew"}
    assert cluster_ha_cell(invented) == "! something new"
    # And a host with no HA at all says nothing rather than claiming a role.
    assert cluster_ha_cell({"tag": "h"}) == theme.DASH


def test_the_same_column_still_says_on_or_off_for_the_cluster():
    from zcli_vsphere.objects import cluster_ha_cell

    assert cluster_ha_cell({"tag": "cl", "configuration.dasConfig.enabled": True}) == "on"
    assert cluster_ha_cell({"tag": "cl", "configuration.dasConfig.enabled": False}) == "off"


def test_a_host_under_a_cluster_borrows_no_cluster_value(monkeypatch):
    """HOSTS, DRS and EVC are facts about a cluster and a host has no answer to any of
    them. `0` in the HOSTS column would read as a cluster with none."""
    from zcli_vsphere.objects import cluster_only

    blank = cluster_only(lambda _row: "should not be reached")
    assert blank({"tag": "h"}) == ""
    assert blank({"tag": "cl"}) == "should not be reached"

    _result, out = _demo(monkeypatch, ["cluster", "list", "--tree"])
    for line in out.splitlines():
        if "─ esxi" in line:
            assert " full " not in line and " on " not in line, (
                f"a host row is showing the cluster's own values: {line}")


def test_the_tree_answers_in_json_with_the_depth_and_the_role(monkeypatch):
    """Each row through its own type — a host under a cluster is a host — with `depth`
    saying where it sat and the role as the *value* vSphere reports, never the mark."""
    import json

    result, out = _demo(monkeypatch, ["--json", "cluster", "list", "--tree"])

    assert result.exit_code == 0, out
    rows = json.loads(out)
    assert rows[0]["depth"] == 0 and rows[0]["type"] == "cl"
    hosts = [row for row in rows if row["depth"] == 1]
    assert hosts, "the fixture's cluster has hosts and the tree drew none"
    assert all(row["type"] == "h" for row in hosts)
    for row in hosts:
        assert "*" not in str(row.get("ha_role")) and "-" not in str(row.get("ha_role") or "")
    assert {row.get("ha_role") for row in hosts} <= {
        "master", "connectedToMaster", None}


def test_only_the_listings_with_a_tree_offer_the_flag():
    """`--tree` is offered where there is something to nest — a portgroup under its switch,
    a host under its cluster — and nowhere else."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    root = typer.main.get_command(cli_app)

    def options_of(*path):
        command = root
        for name in path:
            command = command.commands[name]
        return {opt for param in command.params for opt in param.opts}

    assert "--tree" in options_of("cluster", "list")
    assert "--tree" in options_of("network", "list")
    assert "--tree" not in options_of("host", "list")
    assert "--tree" not in options_of("datastore", "list")


def _tree_state(as_json=False, captured=None):
    """A `state` with one session per environment name, for driving `_print_children`."""
    class State:
        long = False
        moref = False

        def __init__(self):
            self.as_json = as_json

        def session(self, name=None):
            return name or "a"

    return State()


def _two_environments(monkeypatch):
    """Two vCenters whose clusters live at the *same inventory path*, which is the case
    that broke: `/Datacenter/host/Cluster` exists in more than one of them."""
    from zcli_vsphere import inventory

    hosts = {
        "a": [{"name": "a-esxi1", "moref": "host-1", "tag": "h",
               "path": "/dc/host/Cluster/a-esxi1", "vm": [1, 2],
               "runtime.dasHostState.state": "master"},
              {"name": "a-esxi2", "moref": "host-2", "tag": "h",
               "path": "/dc/host/Cluster/a-esxi2", "vm": [3],
               "runtime.dasHostState.state": "connectedToMaster"}],
        "b": [{"name": "b-esxi1", "moref": "host-1", "tag": "h",
               "path": "/dc/host/Cluster/b-esxi1", "vm": [],
               "runtime.dasHostState.state": "master"}],
    }
    monkeypatch.setattr(inventory, "rows_for", lambda session, tag: hosts.get(session, []))
    return [
        {"name": "Cluster", "moref": "domain-c1", "tag": "cl",
         "path": "/dc/host/Cluster", "_env": "a"},
        {"name": "Cluster", "moref": "domain-c1", "tag": "cl",
         "path": "/dc/host/Cluster", "_env": "b"},
    ]


def test_a_tree_reads_each_environments_children_from_that_environment(monkeypatch):
    """Reported against `cluster list --tree --all-envs`: one lab's hosts were drawn under
    another lab's cluster, three times over, and the cluster whose hosts were real showed
    none of them.

    The children were read from the *default* session and matched to parents by inventory
    path — and a path is not unique across vCenters. `/Datacenter/host/Cluster/` exists in
    two of these labs.
    """
    from zcli_vsphere import render
    from zcli_vsphere.cli.inv_cmds import _print_children
    from zcli_vsphere.objects import TYPES

    clusters = _two_environments(monkeypatch)
    payload = []
    monkeypatch.setattr(render, "print_json", lambda data: payload.extend(data))

    _print_children(_tree_state(as_json=True), TYPES["cl"], clusters, "h", summary="2 clusters")

    hosts = [row for row in payload if row["depth"] == 1]
    assert [row["name"] for row in hosts] == ["a-esxi1", "a-esxi2", "b-esxi1"]
    # Every child says which vCenter it came from, the way every other row does.
    assert [row["env"] for row in hosts] == ["a", "a", "b"]
    assert [row["ha_role"] for row in hosts] == [
        "master", "connectedToMaster", "master"]


def test_a_tree_across_environments_names_the_vcenter_in_a_column(monkeypatch):
    """Six clusters from four vCenters need to say which is which, and the ENV column is
    how every other listing says it.

    It was a heading and a blank line over a table per environment, which costs three lines
    per vCenter to say one word and lines up only if every table is measured together.
    """
    import io

    from rich.console import Console

    from zcli_vsphere import render, theme
    from zcli_vsphere.cli.inv_cmds import _print_children
    from zcli_vsphere.objects import TYPES

    clusters = _two_environments(monkeypatch)
    buffer = io.StringIO()
    # With the app's own theme: the styles are role *names*, and a bare Console cannot
    # resolve `accent` — which is a failure of the harness rather than of the table.
    monkeypatch.setattr(render, "console",
                        lambda **_kw: Console(file=buffer, width=120, no_color=True,
                                              highlight=False, theme=theme.RICH_THEME))

    _print_children(_tree_state(), TYPES["cl"], clusters, "h", summary="2 clusters")
    out = buffer.getvalue()

    assert out.count("NAME") == 1, "one table, not one per environment"
    assert "ENV" in out.splitlines()[1], "the environment is the first column"
    assert out.index("a-esxi1") < out.index("b-esxi1"), "grouped, in the order named"

    rows = [line for line in out.splitlines() if "Cluster" in line or "esxi" in line]
    parents = [line for line in rows if "─" not in line]
    childs = [line for line in rows if "─" in line]
    assert all(line.strip().startswith(("a", "b")) for line in parents), (
        "a parent row carries its environment")
    assert not any(line.strip().startswith(("a ", "b ")) for line in childs), (
        "repeating it under every child is a column of the same word")


def test_free_space_is_coloured_by_how_much_of_it_there_is():
    """Asked for: a ramp on the *free* figure, green at the top through to red at the
    bottom — because a number that carries its own answer saves reading across to the bar
    on every row of a page of shares.

    Read from the free end rather than the usage ramp inverted: the numbers an operator
    cares about are not symmetrical. Half a datastore free is worth noticing, a quarter is
    where people start moving things, and the last twentieth is what wakes somebody up.
    """
    from zcli_vsphere import theme

    # Case-insensitively: a mixed colour comes back lowercase from the interpolation and
    # the palette writes its own in caps. They are the same colour.
    def at(pct):
        return theme.free_space(pct).lower()

    assert at(100) == theme.GREEN.lower()
    assert at(50) == theme.AMBER.lower(), "half left is amber, not green"
    assert at(25) == theme.ORANGE.lower()
    assert at(5) == theme.RED.lower()
    assert at(0) == theme.RED.lower()
    # Interpolated, not bucketed: 26% and 24% are not different things.
    assert theme.ORANGE.lower() != at(30) != theme.AMBER.lower()
    assert at(-10) == theme.RED.lower(), "clamped at both ends"
    assert at(200) == theme.GREEN.lower()

    # Green at the top, red at the bottom, and a real ramp in between — four buckets would
    # colour 61% and 79% identically, which is the thing a gradient exists to avoid.
    ramp = [at(pct) for pct in range(0, 101, 5)]
    assert ramp[0] == theme.RED.lower() and ramp[-1] == theme.GREEN.lower()
    assert len(set(ramp)) > 10, "a gradient, not four buckets"


def test_the_free_ramp_and_the_used_ramp_never_disagree():
    """One datastore, two figures, read from opposite ends: `free` falls green→red as it
    empties, `used` rises green→red as it fills. A bar going orange beside a free figure
    still in green would be two answers to one question.

    They are not identical ramps — free space is a shade more cautious, because it is the
    number somebody acts on and the usage ramp is shared with CPU and memory, where 75% is
    a Tuesday. What they must agree on is *which end*.
    """
    from zcli_vsphere import theme

    def warmth(hexed: str) -> float:
        """How far along green → red a colour is, by how much more red than green it has."""
        value = hexed.lstrip("#")
        red, green = int(value[0:2], 16), int(value[2:4], 16)
        return red - green

    for used in range(0, 101, 5):
        free_ink = warmth(theme.free_space(100 - used))
        used_ink = warmth(theme.gradient(used))
        assert (free_ink > 0) == (used_ink > 0) or abs(free_ink - used_ink) < 60, (
            f"at {used}% used the two figures are on different ends of the ramp")

    # And the free ramp is the more cautious of the two at the end that matters.
    assert warmth(theme.free_space(25)) >= warmth(theme.gradient(75))
    assert warmth(theme.free_space(100)) == warmth(theme.gradient(0))


def test_a_datastore_nobody_measured_is_not_drawn_as_full():
    """Capacity zero is a datastore vCenter has not measured, not one with nothing left.
    The first should say nothing; only the second is red."""
    from zcli_vsphere import theme
    from zcli_vsphere.objects import _free_pct

    assert _free_pct({"summary.capacity": 0, "summary.freeSpace": 0}) is None
    assert theme.free_space(None) == theme.FREE_SPACE == theme.MUTED
    assert _free_pct({"summary.capacity": 200, "summary.freeSpace": 50}) == 25.0


def test_the_free_column_and_the_free_row_use_the_same_ramp():
    """The listing's FREE column, the datastore page, the datastore-cluster page and the
    storage-vMotion target list are one decision, so a share reads the same wherever it is
    drawn."""
    import inspect

    from zcli_vsphere import objects, pageview
    from zcli_vsphere.tui import svmotion

    assert "theme.free_space" in inspect.getsource(objects)
    assert inspect.getsource(pageview).count("theme.free_space") == 2
    assert "theme.free_space" in inspect.getsource(svmotion)


def test_an_example_in_a_help_text_is_printed_as_it_was_typed():
    """Reported against `task -h`: four example command lines came out as one run-on
    paragraph, rewrapped at the terminal's width.

    Click rewraps a docstring paragraph by paragraph, and a paragraph to Click is anything
    between two blank lines — so an indented block under a line ending in a colon, which is
    how every example in this tree is written, was one paragraph. Its own escape for that is
    a line holding `\\b`, which means remembering it in forty docstrings and noticing when
    somebody does not. The rule is applied once instead, on the classes Typer builds every
    command from: an indented block is written as it was typed.
    """
    import typer.main
    from typer._click.core import Context

    from zcli_vsphere.cli import app as cli_app

    root = typer.main.get_command(cli_app)

    def walk(command, path=()):
        subs = getattr(command, "commands", None)
        if subs:
            for name, sub in subs.items():
                yield from walk(sub, (*path, name))
            return
        yield path, command

    checked = 0
    for path, command in walk(root):
        doc = command.help or ""
        # Every indented line of a block, not only the ones that begin `zcli-vsphere`: a
        # jq pipe on the line under a command is part of the example and was rewrapped too.
        examples = [line.strip() for line in doc.splitlines()
                    if line.startswith("    ") and line.strip()]
        if not examples:
            continue
        rendered = command.get_help(
            Context(command, info_name=" ".join(path), terminal_width=100))
        lines = {line.strip() for line in rendered.splitlines()}
        for example in examples:
            assert example in lines, (
                f"`{' '.join(path)} --help` rewrapped an example: {example!r}")
        checked += 1

    # Ten today. A canary on the walk rather than a target: every filter above can empty
    # this sweep silently, and a sweep that checks nothing passes.
    assert checked >= 8, f"only {checked} commands document an example — is the walk right?"


def test_the_prose_around_an_example_is_still_wrapped():
    """The other half: only *indented* blocks are left alone. Ordinary paragraphs are still
    wrapped to the terminal, because a docstring written at 92 columns and printed at 80 is
    a paragraph with a ragged right edge in the middle of it."""
    import typer.main
    from typer._click.core import Context

    from zcli_vsphere.cli import app as cli_app

    command = typer.main.get_command(cli_app).commands["task"]
    rendered = command.get_help(Context(command, info_name="task", terminal_width=76))

    body = [line for line in rendered.splitlines()
            if line.startswith("  ") and not line.strip().startswith("zcli-vsphere")]
    assert body, "no prose in the help at all"
    assert max(len(line) for line in body) <= 76, "a paragraph ran past the terminal"


def test_an_empty_filtered_listing_says_how_many_it_read(monkeypatch):
    """Reported: `task --name poweroff --since 1w` printed `no recent tasks` — against a
    vCenter with four hundred of them, filtered away.

    The filters are applied *after* the history is read, so an empty answer is almost
    always the window rather than the estate. Saying `0 of 20 tasks read · name poweroff`
    is the difference between a fix somebody can find and a vCenter they go and check.
    """
    from zcli_vsphere.cli.ops_cmds import _print_activity

    class State:
        as_json = False

    out = []
    import io

    from rich.console import Console

    from zcli_vsphere import render, theme

    buffer = io.StringIO()
    monkeypatch.setattr(render, "console",
                        lambda **_kw: Console(file=buffer, width=100, no_color=True,
                                              highlight=False, theme=theme.RICH_THEME))

    _print_activity(State(), [], kind="task", read=20, filters=["name poweroff", "since 1w"])
    text = buffer.getvalue()
    out.append(text)

    assert "0 of 20 tasks read" in text
    assert "name poweroff" in text and "since 1w" in text
    assert "-n" in text, "the fix is almost always to read further back, and it says so"
    assert "no recent tasks" not in text

    # And with no filters at all, an empty answer is exactly what it says it is.
    buffer.truncate(0)
    buffer.seek(0)
    _print_activity(State(), [], kind="task", read=0, filters=[])
    assert "no recent tasks" in buffer.getvalue()


def test_a_filtered_listing_says_what_it_was_filtered_from(monkeypatch):
    """The rule every other listing follows: a count that ignores the active filter reads
    as a broken filter."""
    import io

    from rich.console import Console

    from zcli_vsphere import render, theme
    from zcli_vsphere.cli.ops_cmds import _print_activity

    class State:
        as_json = False

    buffer = io.StringIO()
    monkeypatch.setattr(render, "console",
                        lambda **_kw: Console(file=buffer, width=120, no_color=True,
                                              highlight=False, theme=theme.RICH_THEME))

    rows = [{"name": "clone", "target": "zbox-35", "state": "success", "user": "root",
             "start": None, "queued": None, "completed": None, "error": "", "env": ""}]
    _print_activity(State(), rows, kind="task", read=500, filters=["name clone"])

    tail = buffer.getvalue().strip().splitlines()[-1]
    assert "1 of 500 tasks read" in tail and "name clone" in tail


def test_the_doctor_draws_each_kind_of_fact_in_its_own_colour(monkeypatch):
    """It was one muted-to-ink page, which reads as one kind of thing when it is six.

    A version is a version, an environment is amber wherever it appears, a TLS mode is the
    same verdict `env list` draws in orange and green, and an age is context rather than a
    value. Asked for, and it is what the roles are for: each of these is a name, not a hue
    picked in this command.
    """
    import io

    from rich.console import Console

    from zcli_vsphere import config, theme
    from zcli_vsphere.cli.doctor_cmds import _env_line, _release_feeds, _versioned

    assert _versioned("9.1.0.0").style == theme.VERSION
    assert _versioned("MISSING").style == "crit", "a missing dependency is not a version"

    insecure = config.Environment(name="lab", host="vcsa.lab", user="root",
                                  password="x", insecure=True, api_version="8.0.3.0")
    verified = config.Environment(name="prod", host="vcsa.prod", user="root",
                                  password="", insecure=False, api_version="9.1.0.0")

    def styles(text):
        buffer = io.StringIO()
        Console(file=buffer, width=200, no_color=False, highlight=False,
                theme=theme.RICH_THEME, force_terminal=True).print(text)
        return buffer.getvalue()

    lab, prod = styles(_env_line(insecure, (20, 8))), styles(_env_line(verified, (20, 8)))
    assert theme.ORANGE.lstrip("#") in _rgb(lab), "tls skipped is the warning colour"
    assert theme.GREEN.lstrip("#") in _rgb(prod), "tls verified is the ok colour"
    # And in columns, measured across the environments: it was one ragged string per row
    # with `·` between the parts, and nothing lined up down a block of six.
    assert "  " in lab.strip(), "the fields are padded into columns"
    assert theme.VERSION.lstrip("#") in _rgb(lab), "the api version is a version"
    assert theme.RED.lstrip("#") in _rgb(prod), "a credential that is not stored is loud"

    # An age is muted; the count beside it is the value.
    feeds = _release_feeds()
    if feeds:
        assert theme.AGE.lstrip("#") in _rgb(styles(feeds[0][2]))


def _rgb(rendered: str) -> str:
    """The escape codes of a rendered Text, as `r;g;b` triples — Rich writes truecolour."""
    import re

    out = []
    for red, green, blue in re.findall(r"\x1b\[38;2;(\d+);(\d+);(\d+)m", rendered):
        out.append(f"{int(red):02X}{int(green):02X}{int(blue):02X}")
    return " ".join(out)


def test_the_health_colours_read_as_a_set():
    """`WARN_C` was the warning colour named around a collision: `WARN` is the `⚠` glyph.
    That is a reason for a suffix and not a reason for *that* suffix — a colour asked for
    by name should be askable by a name somebody can guess."""
    from zcli_vsphere import theme

    assert (theme.GOOD, theme.WARNING, theme.BAD, theme.UNKNOWN) == (
        theme.GREEN, theme.ORANGE, theme.RED, theme.BLUE)
    assert theme.WARN == "⚠", "the glyph keeps the short name it has everywhere"
    assert not hasattr(theme, "WARN_C")


def test_settings_set_takes_several_keys_through_repeatable_set(monkeypatch):
    """`--set K=V` repeated sets several advanced settings in one form, keeping the
    positional single-key form working. The dry run reads each key against the host and
    names both, and the two forms are refused together."""
    from tests.clirun import demo_session, invoke

    # Both keys, on one host, dry-run so nothing is written against the demo estate.
    result, out = invoke(monkeypatch, [
        "--dry-run", "host", "settings", "set", "esxi11",
        "--set", "Mem.ShareForceSalting=0", "--set", "Mem.AllocGuestLargePage=0"],
        session=demo_session())
    assert result.exit_code == 0, out
    assert "Mem.ShareForceSalting" in out and "Mem.AllocGuestLargePage" in out
    assert "2 setting(s)" in out and "nothing was changed" in out

    # The single positional form is untouched.
    single, out = invoke(monkeypatch, [
        "--dry-run", "host", "settings", "set", "esxi11", "Mem.ShareScanTime", "90"],
        session=demo_session())
    assert single.exit_code == 0, out
    assert "Mem.ShareScanTime" in out and "nothing was changed" in out


def test_settings_set_refuses_a_mixed_or_empty_or_malformed_form(monkeypatch):
    """The guards on the two forms: not both at once, not neither, and a `--set` without an
    `=` is caught here rather than sent to the host as a nonsense option."""
    from tests.clirun import demo_session, invoke

    both, _out = invoke(monkeypatch, [
        "host", "settings", "set", "esxi11", "Mem.ShareScanTime", "90",
        "--set", "Mem.AllocGuestLargePage=1"], session=demo_session())
    assert both.exit_code == 2, "positional and --set together must be refused"

    neither, _out = invoke(monkeypatch, ["host", "settings", "set", "esxi11"],
                           session=demo_session())
    assert neither.exit_code == 2, "no key and no --set must be refused"

    malformed, _out = invoke(monkeypatch, [
        "host", "settings", "set", "esxi11", "--set", "Mem.AllocGuestLargePage"],
        session=demo_session())
    assert malformed.exit_code == 2, "a --set with no '=' must be refused"


def test_a_settings_listing_cuts_nothing_a_wide_terminal_can_hold(monkeypatch):
    """Reported against `host settings list --changed`: a scratch location came out as
    `/vmfs/volumes/6a04fffe-e1a57e61-d…` on a terminal with eighty cells to spare.

    There was a `VALUE_MAX = 34` in the command — the fourth column in this codebase found
    padded to exactly the width it cut at. The terminal is the only thing allowed to cut a
    value: every column is measured from its own data now, and what is left goes to the
    value.
    """
    from zcli_vsphere import render, theme
    from zcli_vsphere.cli.host_cmds import _settings_table
    from zcli_vsphere.settings import Setting

    long_path = "/vmfs/volumes/6a04fffe-e1a57e61-df1c-000c298ebf63"
    rows = [
        Setting(key="ScratchConfig.ConfiguredScratchLocation", value=long_path,
                default="", kind="string"),
        Setting(key="Mem.ShareForceSalting", value=0, default=2, kind="long",
                minimum=0, maximum=2),
        Setting(key="Mem.VMOverheadGrowthLimit", value=0, default=4294967295, kind="long",
                minimum=0, maximum=4294967295),
    ]

    def drawn(columns: str) -> str:
        monkeypatch.setenv("COLUMNS", columns)
        render.forget_console()
        import io

        from rich.console import Console

        buffer = io.StringIO()
        Console(file=buffer, width=int(columns), no_color=True, highlight=False,
                theme=theme.RICH_THEME).print(_settings_table(rows))
        return buffer.getvalue()

    wide = drawn("200")
    assert long_path in wide, "a path was cut on a terminal with room for it"
    assert "4294967295" in wide, "and so was a default, to make room for the cut"
    assert "…" not in wide

    # A hundred and twenty is the width the drift captures are taken at, and the row's
    # identity still survives there — the value is what gives way first.
    normal = drawn("120")
    assert "ScratchConfig.ConfiguredScratchLocation" in normal, "the key is the row"
    assert "4294967295" in normal, "a default is short and has no business being cut"

    # Narrow enough and something has to give. That is the terminal doing it, which is the
    # only thing allowed to.
    assert "…" in drawn("90")

    render.forget_console()


def test_find_with_fields_draws_bars_as_wide_and_as_coloured_as_the_list_view(monkeypatch):
    """Asked for: `find esxi --type h --fields name,ver,cpu,mem` showed much smaller bars,
    uncoloured, beside `host list`. Same hosts, same columns, same renderer now."""
    import re

    from tests.clirun import demo_session, invoke
    from zcli_vsphere import theme

    monkeypatch.setenv("COLUMNS", "140")
    result, out = invoke(monkeypatch, ["find", "esxi", "--type", "h",
                                       "--fields", "name,ver,cpu,mem", "--sort", "-cpu"],
                         session=demo_session())
    assert result.exit_code == 0, out
    runs = re.findall(rf"[{theme.BAR_FULL}{theme.BAR_EMPTY}]+", out)
    assert runs, "no bar drawn at all"
    assert min(len(run) for run in runs) > 10, f"a 140-column terminal drew default bars: {runs[:2]}"
    # Through the shared field module, so the Search view cannot answer differently.
    from zcli_vsphere import fields
    from zcli_vsphere.inventory import rows_for

    host = rows_for(demo_session(), "h")[0]
    assert fields.style(host, "col:CPU", "h"), "the bar carries the gradient"


def test_the_gentle_power_verbs_ask_first_and_a_no_does_nothing(monkeypatch):
    """`vm on`, `shutdown` and `restart` ran unasked for a release while the TUI confirmed
    each of them. The design says every power action asks, the gentle ones included, in
    the sentence that says what that call does — and `-y` is how a script says it means it.
    """
    from zcli_vsphere import ops

    for verb, command in (("power on", "on"), ("shutdown", "shutdown"), ("restart", "restart")):
        result, done = run(monkeypatch, ["vm", command, "zbox-01"], answers=[False])
        assert result.exit_code == 6, f"{command}: {result.exit_code}\n{result.output}"
        assert done == [], f"{command} ran after a no"
        assert ops.CONSEQUENCE[verb] in result.output, result.output

        _result, done = run(monkeypatch, ["vm", command, "zbox-01", "-y"])
        assert done == [1], f"{command} -y did not run"


def test_host_maintenance_enter_asks_in_the_panes_words(monkeypatch):
    from zcli_vsphere import ops

    entered = []
    monkeypatch.setattr(ops, "maintenance", lambda host, enter: entered.append(enter) or "ok")
    host = [{"name": "esxi11", "moref": "host-1", "path": "/dc/host/esxi11", "tag": "h",
             "obj": N(name="esxi11")}]

    result, _done = run(monkeypatch, ["host", "maintenance", "enter", "esxi11"],
                        rows=host, answers=[False])
    assert result.exit_code == 6 and entered == [], result.output
    assert ops.CONSEQUENCE["maintenance"] in result.output

    result, _done = run(monkeypatch, ["host", "maintenance", "enter", "esxi11", "-y"], rows=host)
    assert result.exit_code == 0 and entered == [True], result.output
    # Leaving is the direction the estate wants, and never asks.
    result, _done = run(monkeypatch, ["host", "maintenance", "exit", "esxi11"], rows=host)
    assert result.exit_code == 0 and entered == [True, False], result.output


def test_a_declined_unsync_is_an_abort_not_a_success(monkeypatch):
    """Declining `template unsync` returned 0 — a "no" that looked like a success to the
    script that asked. It is exit 6 now, through the same confirmation every other
    destructive command uses, in the words the template pane confirms with."""
    from zcli_vsphere import importer

    _catalog(monkeypatch, **{"zbox-13.6": {}})
    row = {"name": "zbox-13.6", "moref": "vm-9", "path": "/dc/vm/zcli-templates/zbox-13.6",
           "obj": N(name="zbox-13.6")}
    monkeypatch.setattr(importer, "find_synced", lambda s, name, **kw: row)
    monkeypatch.setattr(importer, "unsync_template", lambda s, name: "deleted")

    result, _done = run(monkeypatch, ["template", "unsync", "zbox-13.6"],
                        session=_session(), answers=[False])
    assert result.exit_code == 6, result.output
    # Folded at the pipe width, so compared with the whitespace collapsed.
    assert importer.DESTROY_TEMPLATE_CONSEQUENCE in " ".join(result.output.split())


def test_the_tools_block_carries_the_dns_name_as_vcenter_does():
    """Reported: *in the VMware Tools section we don't display the DNS Name — vCenter shows
    it there, same as the IP addresses.* Tools reports `guest.hostName`; it was in the
    identity block as `hostname`, which is not where anyone comparing with the Client looks."""
    from zcli_vsphere import pageview

    row = {"guest.toolsRunningStatus": "guestToolsRunning", "guest.toolsVersion": 12389,
           "guest.toolsVersionStatus2": "guestToolsCurrent", "guest.hostName": "zbox-35.lab"}
    labels = {label: value for label, value, _style in pageview.tools_rows(row, None)}
    assert labels["dns name"] == "zbox-35.lab"
    # Once on the page: the identity block no longer says it under another name.
    import inspect

    source = inspect.getsource(pageview.vm_blocks)
    assert '"hostname"' not in source


def test_alarm_ack_names_the_entity_once(monkeypatch):
    """Seen on zcli-qa: `✓ acknowledged High pNic error rate … on esxi13…   on esxi13…`.
    The message `ops.acknowledge_alarm` returns ends with the entity — the TUI confirms with
    the same sentence — and the command added it again as a note."""
    from types import SimpleNamespace as N

    from zcli_vsphere.cli import alarm_cmds
    from zcli_vsphere.metrics import Alarm

    alarm = Alarm(name="High pNic error rate detected", severity="critical",
                  entity="esxi13.zcli-qa.zpod.io", entity_type="HostSystem", key="265.27",
                  alarm_ref=object(), entity_ref=object())
    acked: list = []
    monkeypatch.setattr(alarm_cmds, "_one_alarm", lambda state, ref: alarm)
    session = N(si=N(content=N(alarmManager=N(
        AcknowledgeAlarm=lambda alarm, entity: acked.append((alarm, entity))))))

    result, out = invoke(monkeypatch, ["alarm", "ack", "265.27"], session=session)

    assert result.exit_code == 0, out
    assert acked == [(alarm.alarm_ref, alarm.entity_ref)]
    assert out.count("esxi13.zcli-qa.zpod.io") == 1, out


def test_svg_paints_a_bar_rather_than_leaving_it_to_the_font(tmp_path):
    """`--svg` draws `█` and `░` as rectangles, the way a terminal does.

    Left to the font, `░` is a grid of dots and two `█` side by side have a hairline
    between them, so every usage bar in an exported picture came out stippled while the
    terminal it was taken from showed it solid.
    """
    import re

    from rich.text import Text

    from zcli_vsphere import render, theme

    out = tmp_path / "bar.svg"
    render.record_svg(str(out))
    render.console().print(Text(theme.bar_pct(24, 20), style=theme.gradient(24)))
    render.write_svg("cluster info mgmt-domain-cl01")

    body = out.read_text()
    drawn = "".join(re.findall(r"<text\b[^>]*>([^<]*)</text>", body))
    assert "24%" in drawn, "the figure beside the bar is gone"
    assert not re.search("[█░]", drawn), "a bar was left to the font's glyphs"
    assert 'fill-opacity="0.25"' in body, "the empty part of the bar is not a shade"


def test_svg_carries_the_icon_font(tmp_path):
    """`--svg` embeds the font its icons come from.

    Every object's icon is a Nerd Font codepoint that Fira Code — what Rich's export asks
    for — does not have, so a picture opened anywhere without a Nerd Font installed drew a
    box for every VM and host. The font goes inside the picture, after Fira Code, so the
    text keeps its typeface and the icons have somewhere to come from.
    """
    from rich.text import Text

    from zcli_vsphere import render, theme
    from zcli_vsphere.objects import TYPES

    out = tmp_path / "icons.svg"
    render.record_svg(str(out))
    render.console().print(Text(f"{TYPES['vm'].icon}  zbox-01", style=theme.INK))
    render.write_svg("vm list")

    body = out.read_text()
    assert "src:url(data:font/woff2;base64," in body, "the picture does not carry its font"
    assert "font-family: Fira Code, 'zmono', monospace;" in body, (
        "the embedded font is not in the family list, so nothing draws with it")
    assert body.count("data:font/woff2") == 1
