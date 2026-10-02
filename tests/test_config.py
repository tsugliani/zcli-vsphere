"""The encrypted store, and value precedence."""

from __future__ import annotations

import pytest

from zcli_vsphere import config
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit


def _cfg_with_env(**overrides) -> config.Config:
    # One estate's name, one estate's host. This said `cloud` over `vcsa.zcli-qa.zpod.io`,
    # which is the exact shape of the bug that put the wrong vCenter in the header of every
    # picture on the website — in a fixture, where it teaches the pattern.
    env = config.Environment(
        name="zcli-qa", host="vcsa.zcli-qa.zpod.io", user="administrator@zcli-qa.zpod.io",
        password="secret-value", **overrides,
    )
    return config.Config(default_env="zcli-qa", environments={"zcli-qa": env})


@pytest.fixture(autouse=True)
def _forget_passphrase():
    """The unlocked passphrase is cached per process; clear it around every test so one
    test's unlock cannot leak into the next."""
    config._passphrase_cache = None
    yield
    config._passphrase_cache = None


# ── host-field URL normalization ──────────────────────────────────────────────


def test_host_field_strips_a_pasted_url():
    env = config.Environment(name="x", host="https://vcsa.test.com/", user="u")
    assert (env.host, env.port) == ("vcsa.test.com", 443)


def test_host_field_moves_a_pasted_port_into_port():
    env = config.Environment(name="x", host="https://vcsa.test.com:8443/ui", user="u")
    assert (env.host, env.port) == ("vcsa.test.com", 8443)


def test_host_field_keeps_an_explicit_port_over_a_pasted_one():
    env = config.Environment(name="x", host="https://vcsa.test.com:8443/", user="u", port=9999)
    assert (env.host, env.port) == ("vcsa.test.com", 9999)


def test_host_field_leaves_a_bare_fqdn_or_ip_alone():
    assert config.Environment(name="x", host="vcsa.test.com", user="u").host == "vcsa.test.com"
    assert config.Environment(name="x", host="10.0.0.5", user="u").host == "10.0.0.5"


# ── opt-in passphrase on passwords ─────────────────────────────────────────────


def test_no_passphrase_stores_passwords_as_before(monkeypatch):
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    config.save(_cfg_with_env())
    cfg = config.load()
    assert cfg.passphrase is None
    assert config.resolve_env(cfg, "zcli-qa").password == "secret-value"  # no prompt


def test_a_passphrase_seals_the_password_out_of_the_decrypted_blob(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    # Decrypted with the key file beside it, the plaintext password is still not there.
    decrypted = config._fernet().decrypt(config.config_path().read_bytes())
    assert b"secret-value" not in decrypted
    assert b"zcli-enc:" in decrypted


def test_a_sealed_password_unlocks_with_the_passphrase(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    config._passphrase_cache = None
    assert config.resolve_env(config.load(), "zcli-qa").password == "secret-value"


def test_the_wrong_passphrase_is_refused(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    config._passphrase_cache = None
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "wrong")
    with pytest.raises(UsageError):
        config.resolve_env(config.load(), "zcli-qa")


def test_a_sealed_config_without_a_passphrase_errors_rather_than_hangs(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    config._passphrase_cache = None
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    # Guarantee it can never hang on a prompt: getpass must not be reached.
    monkeypatch.setattr("getpass.getpass", lambda *a, **k: pytest.fail("prompted on no TTY"))
    with pytest.raises(UsageError):
        config.resolve_env(config.load(), "zcli-qa")


def test_password_env_var_overrides_a_sealed_password_without_a_passphrase(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    config._passphrase_cache = None
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    monkeypatch.setenv("ZCLI_VSPHERE_PASSWORD", "from-the-env")
    monkeypatch.setattr("getpass.getpass", lambda *a, **k: pytest.fail("prompted despite override"))
    assert config.resolve_env(config.load(), "zcli-qa").password == "from-the-env"


def test_removing_the_passphrase_restores_plaintext(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    config.remove_passphrase(cfg)
    config.save(cfg)
    assert cfg.passphrase is None
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    assert config.resolve_env(config.load(), "zcli-qa").password == "secret-value"  # no prompt


def test_passphrase_ready_gates_prompt_free_sealing(monkeypatch):
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    cfg = _cfg_with_env()
    assert config.passphrase_ready(cfg) is True, "no passphrase set → always ready"
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    config.set_passphrase(cfg, "hunter2")
    config._passphrase_cache = None
    assert config.passphrase_ready(cfg) is True, "env var present → ready"
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    assert config.passphrase_ready(cfg) is False, "sealed, no env var, not unlocked → not ready"


# ── put_environment: add, update, rename ───────────────────────────────────────


def test_put_environment_renames_without_leaving_a_duplicate():
    env = config.Environment(name="old", host="h", user="u", password="p")
    cfg = config.Config(default_env="old", environments={"old": env})
    config.put_environment(cfg, env.model_copy(update={"name": "new"}), original_name="old")
    assert set(cfg.environments) == {"new"}, "the old name must not linger as a duplicate"
    assert cfg.default_env == "new", "the saved default follows the rename"


def test_put_environment_updates_in_place_without_renaming():
    cfg = config.Config(default_env="a", environments={
        "a": config.Environment(name="a", host="h", user="u")})
    config.put_environment(cfg, config.Environment(name="a", host="h2", user="u"), original_name="a")
    assert set(cfg.environments) == {"a"}
    assert cfg.environments["a"].host == "h2"


def test_put_environment_adds_and_makes_the_first_one_default():
    cfg = config.Config()
    config.put_environment(cfg, config.Environment(name="prod", host="h", user="u"))
    assert set(cfg.environments) == {"prod"} and cfg.default_env == "prod"


def test_put_environment_make_default_moves_the_default():
    cfg = config.Config(default_env="a", environments={
        "a": config.Environment(name="a", host="h", user="u"),
        "b": config.Environment(name="b", host="h", user="u")})
    config.put_environment(cfg, cfg.environments["b"], original_name="b", make_default=True)
    assert cfg.default_env == "b"


def test_round_trip_is_encrypted_on_disk():
    config.save(_cfg_with_env())
    blob = config.config_path().read_bytes()
    assert b"secret-value" not in blob, "the password must not be readable on disk"
    assert b"vcsa.zcli-qa.zpod.io" not in blob

    loaded = config.load()
    assert loaded.environments["zcli-qa"].password == "secret-value"


def test_keyfile_is_owner_only():
    config.save(_cfg_with_env())
    mode = config.key_path().stat().st_mode & 0o777
    assert mode == 0o600, f"key file mode is {mode:o}; the whole scheme rests on this"


def test_keyfile_permissions_are_repaired():
    config.save(_cfg_with_env())
    config.key_path().chmod(0o644)
    config.load()
    assert config.key_path().stat().st_mode & 0o077 == 0


def test_a_key_on_a_read_only_mount_is_read_not_refused(monkeypatch):
    """The documented way to browse a shared config is a read-only mount
    (`-v …/config:/config:ro`), where the key cannot be chmodded. A loose-mode key there must
    still be read — refusing to decrypt over a mode we could not have tightened anyway would
    break the browse the mount exists for."""
    from pathlib import Path

    config.save(_cfg_with_env())
    config.key_path().chmod(0o644)  # loose, so the repair path runs and hits chmod

    def refuse(*_a, **_k):
        raise OSError("read-only file system")

    monkeypatch.setattr(Path, "chmod", refuse)
    loaded = config.load()
    assert loaded.environments["zcli-qa"].password == "secret-value"


def test_missing_config_is_not_an_error():
    assert config.load().environments == {}


def test_corrupt_config_reports_the_fix():
    config.save(_cfg_with_env())
    config.key_path().write_bytes(b"0" * 44)
    with pytest.raises(UsageError) as caught:
        config.load()
    assert "key" in (caught.value.hint or "")


def test_precedence_flag_beats_env_beats_config(monkeypatch):
    cfg = _cfg_with_env()
    assert config.resolve_env(cfg).host == "vcsa.zcli-qa.zpod.io"

    monkeypatch.setenv("ZCLI_VSPHERE_HOST", "from-env")
    assert config.resolve_env(cfg).host == "from-env"

    # The flag is the caller's job for host; insecure is the one resolve_env takes.
    monkeypatch.setenv("ZCLI_VSPHERE_INSECURE", "0")
    assert config.resolve_env(cfg).insecure is False
    assert config.resolve_env(cfg, insecure=True).insecure is True


def test_env_vars_alone_work_with_nothing_registered(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_HOST", "ci-vcsa")
    monkeypatch.setenv("ZCLI_VSPHERE_USER", "ci@vsphere.local")
    monkeypatch.setenv("ZCLI_VSPHERE_PASSWORD", "x")
    env = config.resolve_env(config.Config())
    assert (env.host, env.user) == ("ci-vcsa", "ci@vsphere.local")


def test_unknown_environment_names_the_fix():
    with pytest.raises(UsageError) as caught:
        config.resolve_env(_cfg_with_env(), "nope")
    assert "env list" in (caught.value.hint or "")


def test_template_folder_expands_datacenter():
    cfg = _cfg_with_env()
    folder = config.template_folder_for(cfg, cfg.environments["zcli-qa"], "Datacenter")
    assert folder == "/Datacenter/vm/zcli-templates"

    cfg.environments["zcli-qa"].template_folder = "/$dc/vm/gold"
    assert config.template_folder_for(cfg, cfg.environments["zcli-qa"], "DC2") == "/DC2/vm/gold"


def test_show_redacts_secrets():
    dumped = config.export_json(_cfg_with_env(), redacted=True)
    assert "secret-value" not in dumped
    assert "***" in dumped


def test_short_key_helper():
    prop = config.OvfProperty(key="guestinfo.ipaddress")
    assert prop.short_key == "ipaddress"


def test_a_test_cannot_write_the_operator_s_own_config(tmp_path, monkeypatch):
    """This happened, and it cost six registered vCenters and their credentials.

    Holds: AGENTS.md §Never write the operator's own config

    A helper that seeds a template catalog — `config.save(Config(templates=…))`, a *whole*
    new config — was imported out of the test suite and run as a plain script, outside the
    fixture that points `ZCLI_VSPHERE_CONFIG_DIR` at a temporary directory. One call, and
    the environments, the default and the real catalog were gone. `save` is atomic, so it
    was atomically unrecoverable: no Time Machine destination, no snapshot, and passwords
    are redacted at the log sink by design. What came back came back from log lines.

    Under pytest a real config is never the target — the suite is hermetic and conftest
    isolates every run — so pytest loaded plus the isolation variable unset is not a state
    any correct run is in, and refusing is cheaper than being right about which helper was
    careless.

    `config_path` is redirected here as well as the variable unset: if the guard ever stops
    working, this test writes to `tmp_path` rather than proving the point on the machine it
    is running on.
    """
    target = tmp_path / "config.enc"
    monkeypatch.setattr(config, "config_path", lambda: target)
    monkeypatch.delenv("ZCLI_VSPHERE_CONFIG_DIR", raising=False)

    with pytest.raises(UsageError) as refused:
        config.save(_cfg_with_env())

    said = f"{refused.value}{refused.value.detail or ''}{refused.value.hint or ''}"
    assert "ZCLI_VSPHERE_CONFIG_DIR" in said, said
    assert not target.exists(), "the guard let the write through"

    # And the deliberate way out, for anybody who means it.
    monkeypatch.setenv("ZCLI_VSPHERE_ALLOW_REAL_CONFIG", "1")
    config.save(_cfg_with_env())
    assert target.exists()


def test_saving_keeps_the_generation_it_replaced(tmp_path, monkeypatch):
    """`save` takes a whole `Config`, so every caller is one forgotten field away from
    deleting everything it did not mention — and the write is atomic, which makes it
    atomically unrecoverable. One kept copy is the difference between restoring a config
    and reconstructing one out of a log file.

    Holds: AGENTS.md §Never write the operator's own config
    """
    target = tmp_path / "config.enc"
    monkeypatch.setattr(config, "config_path", lambda: target)

    first = _cfg_with_env()
    config.save(first)
    assert not target.with_suffix(".enc.prev").exists(), "nothing to keep on a first save"

    # The accident, in one line: a whole new config that mentions no environments.
    config.save(config.Config(templates={}))
    kept = target.with_suffix(".enc.prev")

    assert kept.exists(), "the replaced generation was not kept"
    assert oct(kept.stat().st_mode)[-3:] == "600", "a config backup readable by anyone"
    monkeypatch.setattr(config, "config_path", lambda: kept)
    assert list(config.load().environments) == list(first.environments), (
        "the kept copy is not the config that was replaced")


def test_a_boolean_ovf_property_is_written_the_way_vcenter_spells_it():
    """Found by running the sequence the website prints, against a real vCenter.

    `template sync` refused with *Invalid value 'false' specified for property
    guestinfo.zboxtui* and took the whole import down with it. The value was the OVA's own
    default, in the OVF spec's spelling, which is lowercase — and `CreateImportSpec` wants
    `True`/`False`. Both surfaces had it: the command line passed the descriptor's default
    through untouched, and the TUI's toggle wrote `"true"`/`"false"` under a comment
    asserting that vSphere wanted exactly that.

    One answer for both, on the property, because only the property knows its type: a
    string whose value happens to be the word `true` must not be capitalised.
    """
    from zcli_vsphere.config import OvfProperty

    flag = OvfProperty(key="guestinfo.zboxtui", label="Enable TUI", type="boolean")
    assert flag.as_vsphere("false") == "False"
    assert flag.as_vsphere("true") == "True"
    # Whatever a person or an OVA might have written it as.
    assert [flag.as_vsphere(v) for v in ("True", "FALSE", "1", "yes", "on", "", None)] == [
        "True", "False", "True", "True", "True", "False", "False"]

    text = OvfProperty(key="guestinfo.hostname", label="Hostname", type="string")
    assert text.as_vsphere("true") == "true", "a string is not a boolean"
    assert text.as_vsphere(None) == "" and text.as_vsphere("zbox-01") == "zbox-01"


# ── The `config` namespace on the command line ───────────────────────────────
#
# Four commands nobody had asserted the *output* of, and the one bug that hid in that:
# `config settings` walked `OPTIONS`, which is one entry per control, so the explorer's
# nine checkboxes printed nine `tree-expanded` rows with the same value beside each.


def test_every_setting_is_listed_once_however_many_controls_it_has(monkeypatch):
    """One row per setting, not one per control.

    `tree_expanded` and `task_columns` are lists, and F10 draws a checkbox per member —
    nine and eight of them. Printed straight through, this command drew the same row nine
    times, each saying the whole list.
    """
    from tests.clirun import invoke
    from zcli_vsphere.config import Settings

    result, out = invoke(monkeypatch, ["config", "settings"])
    assert result.exit_code == 0, out
    for name in Settings.model_fields:
        shown = name.replace("_", "-")
        assert out.count(f"\n  {shown} ") + out.count(f"\n  {shown}\n") <= 1, (
            f"{shown} is listed more than once:\n{out}")
        assert shown in out, f"{shown} is not listed at all"


def test_a_named_setting_prints_what_it_is_for_and_what_it_will_take(monkeypatch):
    """The list is a list; naming one is where the paragraph and the range live."""
    from tests.clirun import invoke

    result, out = invoke(monkeypatch, ["config", "settings", "theme"])
    assert result.exit_code == 0, out
    assert "auto | dark | light" in out, "what it will take"
    assert "asks the terminal what colour it is painted" in out.replace("\n", " "), (
        "and why anyone would change it")
    # The line to run, with a value that is not the one already set — an example that
    # changes nothing is an example of the syntax and of nothing else.
    assert "zcli-vsphere config set theme dark" in out


def test_a_name_that_matches_no_setting_says_so(monkeypatch):
    from tests.clirun import USAGE, invoke

    result, out = invoke(monkeypatch, ["config", "settings", "nonesuch"])
    assert result.exit_code == USAGE, out


def test_config_set_takes_all_four_kinds_of_setting(monkeypatch):
    """Words and lists were unsettable from the CLI: `theme` and `log-level` are strings
    and this asked for a number, and neither list had a spelling at all — so F10 could
    change three settings the command line could only print."""
    from tests.clirun import OK, USAGE, invoke

    for argv, expected in (
        (["config", "set", "icons", "off"], False),
        (["config", "set", "bar-width", "12"], 12),
        (["config", "set", "theme", "light"], "light"),
        (["config", "set", "log-level", "DEBUG"], "DEBUG"),
        (["config", "set", "tree-expanded", "cl,dc"], ["cl", "dc"]),
    ):
        result, out = invoke(monkeypatch, argv)
        assert result.exit_code == OK, out
        attr = argv[2].replace("-", "_")
        assert getattr(config.load().settings, attr) == expected, out

    # `none` empties a list, which is the only way to say "expand nothing".
    invoke(monkeypatch, ["config", "set", "tree-expanded", "none"])
    assert config.load().settings.tree_expanded == []

    # And a value outside what the setting takes is refused *here*, with the range in the
    # message. The field validators would clamp it and print back a number nobody asked
    # for, which reads as the command having silently ignored you.
    for argv in (["config", "set", "theme", "purple"],
                 ["config", "set", "bar-width", "900"],
                 ["config", "set", "tree-expanded", "cl,nope"],
                 ["config", "set", "log-level", "LOUD"]):
        result, out = invoke(monkeypatch, argv)
        assert result.exit_code == USAGE, f"{argv} was accepted:\n{out}"


def test_config_show_is_json_when_it_is_read_by_something_else(monkeypatch):
    """A summary is for a terminal. Piped — which is how `config show | jq` reads it — and
    under `--json`, it is the whole redacted file, unchanged."""
    import json

    from tests.clirun import invoke

    config.save(_cfg_with_env())
    result, out = invoke(monkeypatch, ["config", "show"])
    assert result.exit_code == 0, out
    payload = json.loads(out)
    assert payload["environments"]["zcli-qa"]["password"] == "***", "still redacted"
    assert payload["settings"], "and still the whole file"

    result, flagged = invoke(monkeypatch, ["--json", "config", "show"])
    assert json.loads(flagged) == payload


def test_config_show_says_whether_the_passwords_are_sealed_and_counts_the_guest_logins(monkeypatch):
    """Asked for: after `config passphrase set`, `config show` said nothing about it. The
    summary now has one line on the passwords — sealed and how they unlock, or in the clear
    with the command that seals them — and one on the guest logins the store also holds."""
    from rich.console import Console

    from tests.clirun import invoke

    # The summary is for a terminal; piped, the command is JSON (the test above).
    monkeypatch.setattr(Console, "is_terminal", property(lambda self: True))
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE", raising=False)
    cfg = _cfg_with_env()
    config.put_guest_credential(cfg, "uuid-A", "vm-44", user="root", password="guest-secret",
                                name="zbox-35", label="zcli-qa")
    config.save(cfg)
    result, out = invoke(monkeypatch, ["config", "show"])
    assert result.exit_code == 0, out
    assert "in the clear" in out and "config passphrase set" in out
    assert "GUEST LOGINS" in out and "1 — zcli-vsphere vm guest login --list" in out
    assert "guest-secret" not in out and "secret-value" not in out

    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    result, out = invoke(monkeypatch, ["config", "show"])
    assert "sealed under a passphrase" in out and "ZCLI_VSPHERE_PASSPHRASE" in out, out

    # Sealed, nothing unlocked: it says the question will come at connect time.
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE")
    config._passphrase_cache = None
    result, out = invoke(monkeypatch, ["config", "show"])
    assert "sealed under a passphrase" in out and "asked for when a command connects" in out


def test_config_path_says_which_of_the_paths_are_there(monkeypatch):
    """It listed where things would live. Which of them exist is the first question asked
    of that list, and the log — the one path a bug report needs — was not on it."""
    import re

    from tests.clirun import invoke
    from zcli_vsphere import log as log_mod

    config.save(_cfg_with_env())
    result, out = invoke(monkeypatch, ["config", "path"])
    assert result.exit_code == 0, out
    # Whitespace squeezed out: a temporary directory under `pytest-of-…` is longer than
    # the test console is wide, and a path folded across two lines is still the path.
    flat = re.sub(r"\s+", "", out)
    for path in (config.config_path(), config.key_path(), log_mod.log_path()):
        assert re.sub(r"\s+", "", str(path)) in flat, f"{path} is not in:\n{out}"
    assert "✓" in out, "and the store just saved is marked as being there"


# ── guest logins ride the same passphrase ──────────────────────────────────────


def _cfg_with_guest_login() -> config.Config:
    cfg = _cfg_with_env()
    config.put_guest_credential(cfg, "uuid-A", "vm-44", user="root", password="guest-secret",
                                name="zbox-35", label="zcli-qa")
    return cfg


def test_a_guest_login_is_stored_under_the_vcenter_and_the_moref():
    cfg = _cfg_with_guest_login()
    entry = config.guest_credential(cfg, "uuid-A", "vm-44")
    assert entry is not None and (entry.user, entry.name) == ("root", "zbox-35")
    assert entry.password == "guest-secret", "no passphrase: in the clear, as the environments are"
    assert cfg.vcenter_labels["uuid-A"] == "zcli-qa"
    assert config.guest_credential(cfg, "uuid-B", "vm-44") is None, "another vCenter's vm-44"
    assert config.forget_guest_credential(cfg, "uuid-A", "vm-44")
    assert not config.forget_guest_credential(cfg, "uuid-A", "vm-44")
    assert cfg.guest_credentials == {}, "an emptied vCenter is dropped, not kept as {}"


def test_set_passphrase_seals_the_guest_logins_too(monkeypatch):
    """The one non-additive edit the feature made: `set_passphrase` used to walk the
    environments only, and a guest password left under the old key the day the passphrase
    changes is the exact failure the layer exists to prevent."""
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_guest_login()
    config.set_passphrase(cfg, "hunter2")
    stored = config.guest_credential(cfg, "uuid-A", "vm-44").password
    assert stored.startswith("zcli-enc:") and "guest-secret" not in stored
    assert config.open_password(stored, cfg) == "guest-secret"
    config.save(cfg)
    decrypted = config._fernet().decrypt(config.config_path().read_bytes())
    assert b"guest-secret" not in decrypted and b"secret-value" not in decrypted


def test_changing_the_passphrase_reseals_the_guest_logins_under_the_new_key(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_guest_login()
    config.set_passphrase(cfg, "hunter2")
    first = config.guest_credential(cfg, "uuid-A", "vm-44").password
    # The old passphrase is what unlocks the passwords for re-sealing; the new one is cached
    # by the change, so reading back afterwards needs the variable to say the new one.
    config.set_passphrase(cfg, "hunter3")
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter3")
    second = config.guest_credential(cfg, "uuid-A", "vm-44").password
    assert second != first and second.startswith("zcli-enc:")
    assert config.open_password(second, cfg) == "guest-secret"


def test_remove_passphrase_puts_the_guest_logins_back_in_the_clear(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_guest_login()
    config.set_passphrase(cfg, "hunter2")
    config.remove_passphrase(cfg)
    assert config.guest_credential(cfg, "uuid-A", "vm-44").password == "guest-secret"
    assert cfg.environments["zcli-qa"].password == "secret-value"


def test_a_login_saved_under_a_passphrase_is_sealed_on_the_way_in(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    config.put_guest_credential(cfg, "uuid-A", "vm-44", user="root", password="guest-secret")
    assert config.guest_credential(cfg, "uuid-A", "vm-44").password.startswith("zcli-enc:")


def test_export_json_redacts_the_guest_passwords():
    import json

    cfg = _cfg_with_guest_login()
    shown = json.loads(config.export_json(cfg))
    assert shown["guest_credentials"]["uuid-A"]["vm-44"]["password"] == "***"
    assert shown["guest_credentials"]["uuid-A"]["vm-44"]["user"] == "root"
    assert "guest-secret" not in config.export_json(cfg)
    assert "guest-secret" in config.export_json(cfg, redacted=False)


def test_a_config_written_before_guest_logins_existed_loads_unchanged():
    """A new persisted field defaults empty, so an older store needs no migration."""
    import json

    data = json.loads(_cfg_with_env().model_dump_json())
    del data["guest_credentials"]
    cfg = config.Config.model_validate(data)
    assert cfg.guest_credentials == {}
    assert cfg.environments["zcli-qa"].password == "secret-value"


# ── a stored environment, unsealed for connecting ──────────────────────────────


def test_unsealed_opens_a_sealed_password_and_passes_a_clear_one_through(monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    clear = cfg.environments["zcli-qa"]
    assert config.unsealed(clear, cfg) is clear, "nothing to open, nothing copied"
    config.set_passphrase(cfg, "hunter2")
    sealed = cfg.environments["zcli-qa"]
    opened = config.unsealed(sealed, cfg, prompt=False)
    assert opened.password == "secret-value" and opened.host == sealed.host
    assert sealed.password.startswith("zcli-enc:"), "the stored copy stays sealed"


def test_unsealed_refuses_rather_than_prompts_when_told_not_to(monkeypatch):
    """The TUI's reading: a full-screen app has nowhere to ask, so a sealed password with
    no passphrase to hand is a refusal naming the two ways round it, never a `getpass`."""
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE")
    config._passphrase_cache = None
    with pytest.raises(UsageError) as raised:
        config.unsealed(cfg.environments["zcli-qa"], cfg, prompt=False)
    assert "passphrase-protected" in str(raised.value)
    assert "ZCLI_VSPHERE_PASSPHRASE" in (raised.value.hint or "")
    # Unlocked earlier in the process — which the CLI's connect does — and it opens.
    config._passphrase_cache = "hunter2"
    assert config.unsealed(cfg.environments["zcli-qa"], cfg, prompt=False).password == "secret-value"


def test_connect_refuses_a_sealed_token_by_name_rather_than_trying_it_as_a_password(monkeypatch):
    """`SmartConnect` would report *incorrect user name or password* for a `zcli-enc:` token
    and send somebody to check a password that was right all along."""
    from zcli_vsphere import vsphere

    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = _cfg_with_env()
    config.set_passphrase(cfg, "hunter2")
    with pytest.raises(UsageError) as raised:
        vsphere.connect(cfg.environments["zcli-qa"])
    assert "still sealed" in str(raised.value)
