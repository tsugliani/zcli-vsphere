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
    and reconstructing one out of a log file."""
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
