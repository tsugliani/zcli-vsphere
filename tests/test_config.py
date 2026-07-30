"""The encrypted store, and value precedence."""

from __future__ import annotations

import pytest

from zcli_vsphere import config
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit


def _cfg_with_env(**overrides) -> config.Config:
    env = config.Environment(
        name="cloud", host="vcsa.cloud.zpod.io", user="admin@vsphere.local",
        password="secret-value", **overrides,
    )
    return config.Config(default_env="cloud", environments={"cloud": env})


def test_round_trip_is_encrypted_on_disk():
    config.save(_cfg_with_env())
    blob = config.config_path().read_bytes()
    assert b"secret-value" not in blob, "the password must not be readable on disk"
    assert b"vcsa.cloud.zpod.io" not in blob

    loaded = config.load()
    assert loaded.environments["cloud"].password == "secret-value"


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
    assert config.resolve_env(cfg).host == "vcsa.cloud.zpod.io"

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
    folder = config.template_folder_for(cfg, cfg.environments["cloud"], "Datacenter")
    assert folder == "/Datacenter/vm/zcli-templates"

    cfg.environments["cloud"].template_folder = "/$dc/vm/gold"
    assert config.template_folder_for(cfg, cfg.environments["cloud"], "DC2") == "/DC2/vm/gold"


def test_show_redacts_secrets():
    dumped = config.export_json(_cfg_with_env(), redacted=True)
    assert "secret-value" not in dumped
    assert "***" in dumped


def test_short_key_helper():
    prop = config.OvfProperty(key="guestinfo.ipaddress")
    assert prop.short_key == "ipaddress"
