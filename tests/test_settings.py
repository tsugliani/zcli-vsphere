"""A host's advanced settings: the join, the typing, and the two guards on the write.

The interesting part is not the listing. It is that every value crosses as a string and
vCenter is strict about which type it gets back — a `long` option handed `"60"` is refused
with a fault that names nothing — so the conversion and the range check happen here, where
they can say what was wrong.

The live half is in `tests/test_live_cli.py`, against zcli-qa and cloud: a read on both,
and one setting written and put straight back.
"""

from __future__ import annotations

import json

import pytest

from tests.clirun import demo_session, invoke
from zcli_vsphere import inventory, settings
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit


def cli(monkeypatch, argv, **kwargs):
    return invoke(monkeypatch, argv, session=demo_session(), **kwargs)


def rows():
    session = demo_session()
    host = inventory.rows_for(session, "h")[0]
    return settings.read(session, host["obj"])


def one(key: str) -> settings.Setting:
    return settings.one(rows(), key)


# ── the join ─────────────────────────────────────────────────────────────────


def test_a_setting_carries_what_it_is_and_what_it_may_be():
    """Two lists joined. `config.option` is the value and nothing else; `config.optionDef`
    is the type, the default, the range and vSphere's own sentence about it. Either alone
    answers nothing — 60 means nothing until the default beside it is 60 as well."""
    item = one("Mem.ShareScanTime")

    assert item.value == 60
    assert item.default == 60
    assert item.kind == "long"
    assert (item.minimum, item.maximum) == (10, 600)
    assert item.range_text == "10-600"
    assert item.summary, "the definition carries a sentence and the join has to keep it"
    assert not item.changed


def test_the_four_memory_settings_the_command_was_written_for_are_all_there():
    """Named rather than counted: these are what an operator audits across a cluster, and
    the recorded estate keeps the whole `Mem.` family so a test can ask for them by name."""
    found = {item.key: item for item in settings.matching(rows(), "Mem.Share")}

    for key in ("Mem.ShareForceSalting", "Mem.ShareScanTime", "Mem.ShareScanGHz"):
        assert key in found, f"{key} is not in the fixture"
        assert found[key].kind == "long"
    assert one("Mem.MemZipMaxPct").maximum == 100


def test_a_key_the_host_carries_without_a_definition_still_reads():
    """Ninety-odd keys on a 9.x host have no `optionDef` at all. They are settings like any
    other — the type is taken from the value, and the default is *unknown*, which is not
    the same as "the same as now"."""
    made_up = settings.Setting(key="Some.Undeclared", value=7)

    assert made_up.kind == "string" or made_up.default is None
    assert not made_up.changed, "unknown default cannot mean changed"


def test_changed_is_the_default_differing_and_nothing_else():
    assert settings.Setting(key="a", value=2, default=1).changed
    assert not settings.Setting(key="a", value=1, default=1).changed
    assert not settings.Setting(key="a", value=1).changed, "no default declared"


def test_the_per_logger_syslog_family_is_never_counted_as_changed():
    """The carve-out, tested because it is a carve-out. `Syslog.loggers.*.rotate` declares
    a default of 0 meaning *take the global one*, so every logger on every host would read
    as modified — two hundred rows burying the fifteen somebody actually changed."""
    inherited = settings.Setting(key="Syslog.loggers.hostd.rotate", value=8, default=0)
    ordinary = settings.Setting(key="Syslog.global.defaultRotate", value=8, default=0)

    assert not inherited.changed
    assert ordinary.changed, "the carve-out is that family and not the value zero"


# ── finding one ──────────────────────────────────────────────────────────────


def test_a_key_is_matched_without_regard_to_case():
    """Nobody types `Mem.ShareForceSalting` correctly from memory."""
    assert settings.one(rows(), "mem.shareforcesalting").key == "Mem.ShareForceSalting"


def test_a_miss_answers_with_what_was_close():
    """"No such setting" against thirteen hundred of them is a dead end."""
    with pytest.raises(UsageError) as raised:
        settings.one(rows(), "Mem.ShareForce")

    assert "Mem.ShareForceSalting" in (raised.value.detail or "")


def test_the_filter_is_a_substring_until_it_looks_like_a_glob():
    every = rows()

    assert settings.matching(every, "mem.share"), "a bare word is a substring, any case"
    starts = settings.matching(every, "Mem.*")
    assert starts and all(item.key.startswith("Mem.") for item in starts)
    assert not settings.matching(every, "Mem.*")[0].key.startswith("Syslog")
    assert len(settings.matching(every, None)) == len(every)


def test_the_filter_takes_several_comma_separated_terms_as_a_union():
    """The two exact keys an operator audits together, asked for in one filter — the union
    of the terms, and in the host's own order rather than the order they were typed."""
    every = rows()

    got = [item.key for item in settings.matching(
        every, "Mem.ShareForceSalting, Mem.ShareScanGHz")]
    assert set(got) == {"Mem.ShareForceSalting", "Mem.ShareScanGHz"}, got
    # Host order, not ask order: whichever the fixture lists first comes first.
    ordering = [item.key for item in every]
    assert got == sorted(got, key=ordering.index)

    # Substring and glob terms mix freely, and whitespace around a comma is ignored.
    mixed = {item.key for item in settings.matching(every, "ShareScanTime , Mem.ShareForce*")}
    assert "Mem.ShareScanTime" in mixed and "Mem.ShareForceSalting" in mixed
    # An empty term (a trailing comma) is not "match everything".
    assert len(settings.matching(every, "Mem.ShareScanTime,")) == 1


# ── typing a value ───────────────────────────────────────────────────────────


def test_a_number_is_parsed_as_a_number():
    """The bug this exists to prevent: `OptionValue(key=…, value="60")` carries the string
    into the SOAP body and vCenter refuses it, naming nothing."""
    item = one("Mem.ShareScanTime")

    assert settings.parse(item, "90") == 90
    assert isinstance(settings.parse(item, "90"), int)


def test_a_number_outside_the_declared_range_is_refused_here():
    """One round trip saved, and a message that names the range instead of a fault that
    says `InvalidArgument`."""
    item = one("Mem.ShareScanTime")

    with pytest.raises(UsageError) as high:
        settings.parse(item, "900")
    assert "600" in f"{high.value} {high.value.hint or ''}"

    with pytest.raises(UsageError):
        settings.parse(item, "1")
    with pytest.raises(UsageError) as text:
        settings.parse(item, "sixty")
    assert "number" in str(text.value)


def test_a_bool_takes_the_words_people_type():
    item = settings.Setting(key="X", value=False, default=False, kind="bool")

    assert settings.parse(item, "true") is True
    assert settings.parse(item, "on") is True
    assert settings.parse(item, "0") is False
    with pytest.raises(UsageError):
        settings.parse(item, "maybe")


def test_a_choice_takes_one_of_its_choices():
    item = settings.Setting(key="X", value="info", kind="choice",
                            choices=("none", "info", "verbose"))

    assert settings.parse(item, "verbose") == "verbose"
    with pytest.raises(UsageError) as raised:
        settings.parse(item, "loud")
    assert "verbose" in (raised.value.hint or "")


# ── the commands ─────────────────────────────────────────────────────────────


def test_the_listing_draws_every_setting_with_its_default(monkeypatch):
    result, out = cli(monkeypatch, ["host", "settings", "list", "esxi11"])

    assert result.exit_code == 0, out
    assert "Mem.ShareScanTime" in out
    assert "DEFAULT" in out and "RANGE" in out
    assert "settings" in out, "the count says what was counted"


def test_the_listing_can_be_filtered_and_narrowed_to_what_changed(monkeypatch):
    result, out = cli(monkeypatch, ["host", "settings", "list", "esxi11",
                                    "--filter", "Mem.Share"])
    assert result.exit_code == 0, out
    assert "Mem.ShareScanTime" in out
    assert "Syslog" not in out
    assert "filter: Mem.Share" in out, "a filtered count has to echo the filter"

    result, out = cli(monkeypatch, ["host", "settings", "list", "esxi11", "--changed"])
    assert result.exit_code == 0, out
    assert "not the default" in out


def test_the_listing_answers_in_values(monkeypatch):
    """A payload is built from values: a number stays a number, an unknown default is
    `null` and never `—`, and nothing carries the table's ellipsis."""
    result, out = cli(monkeypatch, ["--json", "host", "settings", "list", "esxi11",
                                    "--filter", "Mem.Share"])

    assert result.exit_code == 0, out
    payload = json.loads(out)
    scan = next(item for item in payload if item["key"] == "Mem.ShareScanTime")
    assert scan["value"] == 60 and isinstance(scan["value"], int)
    assert scan["min"] == 10 and scan["max"] == 600
    assert scan["changed"] is False
    assert all("…" not in json.dumps(item) for item in payload)


def test_get_shows_one_setting_and_what_it_is_for(monkeypatch):
    result, out = cli(monkeypatch, ["host", "settings", "get", "esxi11",
                                    "Mem.ShareForceSalting"])

    assert result.exit_code == 0, out
    assert "SETTING" in out
    assert "Mem.ShareForceSalting" in out
    assert "salting" in out.lower(), "vSphere's own sentence is the point of `get`"


def test_set_says_what_it_would_do_and_does_nothing(monkeypatch):
    result, out = cli(monkeypatch, ["--dry-run", "host", "settings", "set", "esxi11",
                                    "Mem.ShareScanTime", "90"])

    assert result.exit_code == 0, out
    assert "would set Mem.ShareScanTime" in out
    assert "60" in out and "90" in out, "a plan names the value it would replace"
    assert "nothing was changed" in out


def test_set_asks_before_changing_how_a_host_behaves(monkeypatch):
    """The confirmation is the last guard, and it carries the old value because that is
    what an operator types to put it back — there is no `rm` for a setting."""
    from zcli_vsphere import settings as settings_mod

    written = []
    monkeypatch.setattr(settings_mod, "write",
                        lambda session, host, item, value: written.append((item.key, value)))

    result, out = cli(monkeypatch, ["host", "settings", "set", "esxi11",
                                    "Mem.ShareScanTime", "90"], answers=[False])

    assert written == [], "it wrote after the operator declined"
    assert result.exit_code != 0


def test_setting_a_value_it_already_has_is_said_rather_than_sent(monkeypatch):
    """The outcome asked for is the outcome that holds. Not a failure, not a write, and
    not a confirmation for something that would change nothing."""
    from zcli_vsphere import settings as settings_mod

    monkeypatch.setattr(settings_mod, "write", lambda *a, **k: pytest.fail("it wrote"))

    result, out = cli(monkeypatch, ["host", "settings", "set", "esxi11",
                                    "Mem.ShareScanTime", "60"])

    assert result.exit_code == 0, out
    assert "already" in out


def test_set_refuses_a_key_the_host_does_not_have(monkeypatch):
    result, out = cli(monkeypatch, ["host", "settings", "set", "esxi11",
                                    "Mem.NoSuchThing", "1"])
    assert result.exit_code == 2, out


def test_there_is_no_add_and_no_rm():
    """Asserted rather than assumed, because both were asked about. The catalogue is fixed
    by the ESXi build — `UpdateOptions` against a key the host does not declare is refused
    — and nothing removes one. A verb that cannot work is worse than a verb that is absent.
    """
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    group = typer.main.get_command(cli_app).commands["host"].commands["settings"]
    visible = {name for name, command in group.commands.items()
               if not getattr(command, "hidden", False)}

    assert visible == {"list", "get", "set"}, "no add, no rm, and no third spelling"


# ── the host page says the same thing ────────────────────────────────────────


def test_the_host_page_shows_what_was_changed(monkeypatch):
    """The parity half: the page cannot list thirteen hundred values, so it lists the ones
    that are *news* — and names the command that lists the rest."""
    from zcli_vsphere import hostview

    session = demo_session()
    host = inventory.rows_for(session, "h")[0]
    detail = type("Detail", (), {"settings": settings.read(session, host["obj"])})()
    rows_shown = hostview._settings_rows(detail)

    assert rows_shown, "the fixture's host has changed settings and the page shows none"
    text = " ".join(str(line) for _label, line, _style in rows_shown)
    assert "was" in text, "a changed setting is only news beside what it was"
    assert "\n" not in text, "a page row is one line — Config.Etc.motd is a login banner"

# The `advanced-settings` payload is asserted live, in `tests/test_live_cli.py`: every
# section of a host's *configuration* is built from `hostinfo.gather`, which needs a real
# `HostConfigInfo` — the recorded estate answers none of them, which is why the sweep in
# `test_documented_commands.py` skips `-s storage-devices` and its neighbours too.


# ── one host, or every host in a cluster ─────────────────────────────────────


def test_a_cluster_names_every_host_in_it():
    """The question this command exists for is rarely about one host. A memory tunable
    applied to one host of three is a cluster whose hosts behave differently under
    pressure, which is worse than not having applied it at all.

    Matched on the inventory path rather than on the cluster's `host` property: that
    property is a list of managed objects, and the path is a string every row already
    carries — including in the recording, where the member list is a count.
    """
    from zcli_vsphere.cli.host_cmds import _hosts_named

    session = demo_session()
    hosts = _hosts_named(session, "mgmt-domain-cl01")

    assert len(hosts) == 3
    assert all(row["path"].startswith("/mgmt-domain-dc01/host/mgmt-domain-cl01/")
               for row in hosts)


def test_a_glob_and_a_list_and_a_single_host_all_name_hosts():
    from zcli_vsphere.cli.host_cmds import _hosts_named

    session = demo_session()

    assert len(_hosts_named(session, "esxi11")) == 1
    assert len(_hosts_named(session, "esxi1*")) == 3, "the short name matches too"
    assert len(_hosts_named(session, "esxi11, esxi12")) == 2
    # A cluster and one of its own hosts is not that host twice.
    assert len(_hosts_named(session, "mgmt-domain-cl01, esxi11")) == 3


def test_a_name_that_is_neither_a_host_nor_a_cluster_is_refused():
    from zcli_vsphere.cli.host_cmds import _hosts_named
    from zcli_vsphere.errors import ZcliError

    session = demo_session()
    # A name that is neither reaches the cluster lookup and fails there, as not-found —
    # which is the right family, because the thing that is missing is an object.
    with pytest.raises(ZcliError):
        _hosts_named(session, "nosuchthing")
    # A glob that matches nothing is a usage error: the pattern is the thing at fault.
    with pytest.raises(UsageError):
        _hosts_named(session, "esxi9*")


def test_a_cluster_listing_names_the_host_on_every_row(monkeypatch):
    """The rule the `env` field follows when a run spans more than one vCenter, applied to
    hosts for the same reason: a row from three hosts is not identifiable without it."""
    result, out = cli(monkeypatch, ["--json", "host", "settings", "list",
                                    "mgmt-domain-cl01", "--filter", "Mem.ShareScanTime"])

    assert result.exit_code == 0, out
    rows_out = json.loads(out)
    assert len(rows_out) == 3, "one row per host"
    assert {row["host"] for row in rows_out} == {
        "esxi11.zcli-qa.zpod.io", "esxi12.zcli-qa.zpod.io", "esxi13.zcli-qa.zpod.io"}

    # One host, and the field is absent — the payload for a single host is what it was.
    _result, single = cli(monkeypatch, ["--json", "host", "settings", "list", "esxi11",
                                        "--filter", "Mem.ShareScanTime"])
    assert "host" not in json.loads(single)[0]


def test_a_cluster_listing_says_whether_the_hosts_agree(monkeypatch):
    """The line that makes it worth reading: comparing three tables by eye is the work
    this removes, and a setting that differs on one host is the whole finding."""
    result, out = cli(monkeypatch, ["host", "settings", "list", "mgmt-domain-cl01",
                                    "--filter", "Mem.ShareScanTime"])

    assert result.exit_code == 0, out
    assert "every host agrees" in out


def test_a_cluster_wide_set_plans_every_host(monkeypatch):
    result, out = cli(monkeypatch, ["--dry-run", "host", "settings", "set",
                                    "mgmt-domain-cl01", "Mem.ShareScanTime", "90"])

    assert result.exit_code == 0, out
    assert "3 host(s)" in out
    for host in ("esxi11", "esxi12", "esxi13"):
        assert host in out
    assert "nothing was changed" in out


def test_a_cluster_wide_set_writes_once_per_host(monkeypatch):
    """One host at a time on the wire, deliberately: `UpdateOptions` applies a list whole,
    so a batch that fails names the fault rather than which host or key caused it."""
    from zcli_vsphere import settings as settings_mod

    written = []
    monkeypatch.setattr(settings_mod, "write",
                        lambda session, host, item, value: written.append(
                            (getattr(host, "name", "?"), item.key, value)))

    result, out = cli(monkeypatch, ["host", "settings", "set", "mgmt-domain-cl01",
                                    "Mem.ShareScanTime", "90"], answers=[True])

    assert result.exit_code == 0, out
    assert len(written) == 3, written
    assert {name for name, _key, _value in written} == {
        "esxi11.zcli-qa.zpod.io", "esxi12.zcli-qa.zpod.io", "esxi13.zcli-qa.zpod.io"}
    assert {value for _n, _k, value in written} == {90}


def test_hosts_that_already_hold_the_value_are_not_written(monkeypatch):
    """Running the loop twice writes nothing the second time, which is what makes it safe
    to leave in the script that builds a lab."""
    from zcli_vsphere import settings as settings_mod

    monkeypatch.setattr(settings_mod, "write", lambda *a, **k: pytest.fail("it wrote"))

    result, out = cli(monkeypatch, ["host", "settings", "set", "mgmt-domain-cl01",
                                    "Mem.ShareScanTime", "60"])

    assert result.exit_code == 0, out
    assert out.count("already") == 3
