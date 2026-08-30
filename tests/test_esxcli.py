"""The esxcli engine and its command, without a vCenter.

The wire round trip is covered by the live tier — a real host has a real handler and the
recorded estate does not. What is covered here is everything up to and back from that call:
the names derived for the wire, the arguments serialized onto it, the XML parsed off it, and
the command's own decisions — that a change may not fan out, that it is confirmed first,
that a dry run sends nothing. The reflection types are registered as a side effect of the
first call and the injection is asserted to be idempotent, because it mutates a global.
"""

from __future__ import annotations

import types

import pytest

from zcli_vsphere import esxcli
from zcli_vsphere.errors import UsageError
from zcli_vsphere.esxcli import EsxcliError

pytestmark = pytest.mark.unit


# ── deriving the wire names ──────────────────────────────────────────────────
def test_a_command_line_splits_into_namespace_verb_and_options():
    assert esxcli.split_command(["system", "version", "get"]) == (["system", "version"], "get", [])
    assert esxcli.split_command(["network", "ip", "interface", "ipv4", "get"]) == (
        ["network", "ip", "interface", "ipv4"], "get", [])


def test_options_are_read_after_the_command_in_both_spellings():
    _ns, _verb, options = esxcli.split_command(
        ["system", "module", "parameters", "list", "--module", "vmkusb"])
    assert options == [("module", "vmkusb")]
    _ns, _verb, equals = esxcli.split_command(
        ["network", "firewall", "ruleset", "set", "--ruleset-id=sshServer", "--enabled", "true"])
    assert equals == [("rulesetId", "sshServer"), ("enabled", "true")]


def test_a_bare_flag_is_a_boolean_true():
    _ns, verb, options = esxcli.split_command(["system", "coredump", "network", "get", "--verbose"])
    assert verb == "get"
    assert options == [("verbose", "true")]


def test_a_hyphenated_option_becomes_its_camelcase_parameter_name():
    assert esxcli._option_name("--ruleset-id") == "rulesetId"
    assert esxcli._option_name("--module") == "module"
    assert esxcli._option_name("--interface-name") == "interfaceName"


def test_the_wire_names_follow_the_namespace():
    assert esxcli.moid_for(["network", "ip", "interface", "ipv4"]) == \
        "ha-cli-handler-network-ip-interface-ipv4"
    assert esxcli.method_for(["system", "version"], "get") == "vim.EsxCLI.system.version.get"


def test_only_get_and_list_read():
    assert esxcli.is_read("get") and esxcli.is_read("list")
    assert not esxcli.is_read("set")
    assert not esxcli.is_read("reload")


def test_a_namespace_without_a_verb_is_a_usage_error():
    with pytest.raises(UsageError):
        esxcli.split_command(["system"])
    with pytest.raises(UsageError):
        esxcli.split_command([])


def test_an_argument_after_the_options_is_a_usage_error():
    with pytest.raises(UsageError):
        esxcli.split_command(["system", "version", "get", "--flag", "v", "stray"])


# ── parsing the XML result ───────────────────────────────────────────────────
_XSI = 'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"'


def test_a_single_structure_parses_to_a_dict():
    xml = f'<obj xsi:type="V" {_XSI}><Build>b1</Build><Version>9.1.0</Version></obj>'
    assert esxcli.parse_response(xml) == {"Build": "b1", "Version": "9.1.0"}


def test_a_table_parses_to_a_list_of_dicts():
    xml = (f'<obj xsi:type="ArrayOfDataObject" {_XSI}>'
           '<DataObject xsi:type="R"><Name>vmk0</Name></DataObject>'
           '<DataObject xsi:type="R"><Name>vmk1</Name></DataObject></obj>')
    assert esxcli.parse_response(xml) == [{"Name": "vmk0"}, {"Name": "vmk1"}]


def test_a_repeated_field_on_a_structure_is_a_list_not_the_object():
    # Two DNS servers are a list-valued field, not two objects — disambiguated by the
    # xsi:type, which is not an ArrayOf here.
    xml = f'<obj xsi:type="NameServerList" {_XSI}><DNSServers>a</DNSServers><DNSServers>b</DNSServers></obj>'
    assert esxcli.parse_response(xml) == {"DNSServers": ["a", "b"]}


def test_an_empty_response_is_none():
    assert esxcli.parse_response("") is None
    assert esxcli.parse_response("   ") is None


# ── registration is idempotent ───────────────────────────────────────────────
def test_registering_injects_the_getter_and_keeps_the_host_intact():
    from pyVmomi import vim

    esxcli.register()
    assert hasattr(vim.HostSystem, "RetrieveManagedMethodExecuter")
    # A repeat is a no-op rather than the "Duplicate wsdl method" a re-registration raises,
    # and the host's own methods are untouched.
    esxcli.register()
    assert hasattr(vim.HostSystem, "EnterMaintenanceMode_Task")


# ── invocation, against a fake executer ──────────────────────────────────────
class _FakeMME:
    def __init__(self, *, response=None, fault=None, raises=None):
        self.response, self.fault, self.raises = response, fault, raises
        self.calls: list = []

    def ExecuteSoap(self, moid, version, method, argument):
        self.calls.append((moid, version, method, argument))
        if self.raises:
            raise self.raises
        return types.SimpleNamespace(response=self.response, fault=self.fault)


class _FakeHost:
    def __init__(self, mme):
        self._mme = mme

    def RetrieveManagedMethodExecuter(self):
        return self._mme


class _FakeSession:
    def __init__(self):
        self.content = types.SimpleNamespace(
            about=types.SimpleNamespace(apiVersion="9.1.0.0"))

    def retrying(self, call):
        return call()


def test_run_serializes_the_arguments_and_parses_the_response():
    mme = _FakeMME(response=f'<obj xsi:type="V" {_XSI}><Version>9.1.0</Version></obj>')
    out = esxcli.run(_FakeSession(), _FakeHost(mme),
                     ["system", "module", "parameters"], "list", [("module", "vmkusb")])
    assert out == {"Version": "9.1.0"}
    moid, version, method, argument = mme.calls[0]
    assert moid == "ha-cli-handler-system-module-parameters"
    assert version == "urn:vim25/9.1.0.0"
    assert method == "vim.EsxCLI.system.module.parameters.list"
    # The value is wrapped in its parameter element — the plain string is what the host
    # refuses with `argument[0]`.
    assert argument[0].name == "module"
    assert argument[0].val == "<module>vmkusb</module>"


def test_run_escapes_a_value_that_carries_xml():
    mme = _FakeMME(response=f'<obj xsi:type="V" {_XSI}><ok>1</ok></obj>')
    esxcli.run(_FakeSession(), _FakeHost(mme), ["a", "b"], "set", [("host", "a&b<c")])
    assert mme.calls[0][3][0].val == "<host>a&amp;b&lt;c</host>"


def test_a_host_side_fault_becomes_an_esxcli_error():
    mme = _FakeMME(fault=types.SimpleNamespace(faultMsg="module not found", faultDetail=None))
    with pytest.raises(EsxcliError) as caught:
        esxcli.run(_FakeSession(), _FakeHost(mme), ["system", "module"], "get", [])
    assert "module not found" in (caught.value.detail or "")


def test_the_fault_reason_is_read_from_the_faultdetail_not_the_useless_key():
    # `faultMsg` is always the unlocalised `EsxCLI.CLIFault.summary`; the sentence the host
    # actually gave — the one its own esxcli prints — is an errMsg inside faultDetail.
    detail = ('<obj xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
              '<fault xsi:type="VimEsxCLICLIFault">'
              '<errMsg>No BMC Device found</errMsg></fault>'
              '<localizedMessage>EsxCLI.CLIFault.summary</localizedMessage></obj>')
    fault = types.SimpleNamespace(faultMsg="EsxCLI.CLIFault.summary", faultDetail=detail)
    assert esxcli._fault_message(fault) == "No BMC Device found"
    # With no errMsg to find, the key is the only thing there is.
    bare = types.SimpleNamespace(faultMsg="a plain reason", faultDetail=None)
    assert esxcli._fault_message(bare) == "a plain reason"


def test_a_refused_call_becomes_an_esxcli_error():
    mme = _FakeMME(raises=RuntimeError("A specified parameter was not correct: method"))
    with pytest.raises(EsxcliError):
        esxcli.run(_FakeSession(), _FakeHost(mme), ["system", "bogus"], "get", [])


# ── discovery: browsing the command tree ─────────────────────────────────────
_TREE = [
    {"Namespace": "network.ip.interface", "Command": "list", "Description": "list vmknics"},
    {"Namespace": "network.ip.interface.ipv4", "Command": "get", "Description": "ipv4 get"},
    {"Namespace": "network.firewall", "Command": "get", "Description": "firewall get"},
    {"Namespace": "system.version", "Command": "get", "Description": "the build"},
    {"Namespace": "system.syslog.config", "Command": "set", "Description": "set the loghost"},
]


def test_browse_lists_child_namespaces_and_direct_commands():
    namespaces, commands = esxcli.browse(_TREE, ["network"])
    assert namespaces == ["firewall", "ip"]
    assert commands == []
    namespaces, commands = esxcli.browse(_TREE, ["system", "version"])
    assert namespaces == []
    assert commands == [("get", "the build")]


def test_browse_at_the_root_lists_the_top_level_namespaces():
    namespaces, _commands = esxcli.browse(_TREE, [])
    assert namespaces == ["network", "system"]


def test_is_command_and_is_namespace_tell_a_leaf_from_a_prefix():
    assert esxcli.is_command(_TREE, ["system", "version", "get"])
    assert not esxcli.is_command(_TREE, ["system", "version"])
    assert esxcli.is_namespace(_TREE, ["network", "ip"])
    assert not esxcli.is_namespace(_TREE, ["network", "bogus"])


def test_longest_known_prefix_walks_back_past_a_typo():
    assert esxcli.longest_known_prefix(_TREE, ["system", "version", "got"]) == ["system", "version"]
    assert esxcli.longest_known_prefix(_TREE, ["nope"]) == []


# ── the command's own decisions ──────────────────────────────────────────────
def _demo():
    from tests.clirun import demo_session

    return demo_session()


def test_a_change_may_not_fan_out_over_a_cluster(monkeypatch):
    from tests.clirun import invoke

    # The tree tells the command this is a real change and not a namespace; the fixture has
    # no host to answer that, so it is stubbed here.
    monkeypatch.setattr(esxcli, "command_tree", lambda *a, **k: _TREE)
    result, out = invoke(
        monkeypatch,
        ["host", "esxcli", "mgmt-domain-cl01", "--", "system", "syslog", "config",
         "set", "--loghost", "udp://x"],
        session=_demo())
    assert result.exit_code == 2, out


def test_a_dry_run_of_a_cluster_change_refuses_before_the_plan(monkeypatch):
    """A `--dry-run` over a cluster must refuse a change, not print a tidy plan for what the
    real command would refuse — the exact fault the dry-run sweep exists to catch. And it
    must refuse on the host count alone, before the command tree, so a fixture with no esxcli
    still exercises it and the guard runs first."""
    from tests.clirun import invoke

    # command_tree is left to explode: if the refusal reached it, this would fail against the
    # fixture (which has no esxcli), which is the proof the guard fires first, on `several`.
    def _explode(*_a, **_k):
        raise AssertionError("command_tree was reached — the cluster refusal came too late")

    monkeypatch.setattr(esxcli, "command_tree", _explode)
    result, out = invoke(
        monkeypatch,
        ["--dry-run", "host", "esxcli", "mgmt-domain-cl01", "--", "system", "syslog", "reload"],
        session=_demo())
    assert result.exit_code == 2, out
    assert "would run" not in out.lower(), "a plan was printed for a refused cluster change"


def test_a_dry_run_of_a_read_names_the_call_and_does_not_reach_the_host(monkeypatch):
    """`--dry-run` stops before the host for a read as much as a change — the flag's one
    promise is that it does not touch what it is pointed at. A read used to fan out and run
    live under `--dry-run`; `esxcli.run` is left to explode here, so reaching it fails."""
    from tests.clirun import invoke

    def _explode(*_a, **_k):
        raise AssertionError("esxcli.run was reached — a dry run must not touch the host")

    monkeypatch.setattr(esxcli, "run", _explode)
    result, out = invoke(
        monkeypatch,
        ["--dry-run", "host", "esxcli", "esxi11", "--", "system", "version", "get"],
        session=_demo())
    assert result.exit_code == 0, out
    assert "would run" in out.lower()


def test_an_incomplete_command_lists_what_is_under_it(monkeypatch):
    import json

    from tests.clirun import invoke

    monkeypatch.setattr(esxcli, "command_tree", lambda *a, **k: _TREE)
    result, out = invoke(monkeypatch, ["host", "esxcli", "esxi11", "--", "network"],
                         session=_demo())
    assert result.exit_code == 0, out
    assert "firewall" in out and "ip" in out and "NAMESPACES" in out

    result, out = invoke(monkeypatch, ["--json", "host", "esxcli", "esxi11"], session=_demo())
    payload = json.loads(out)
    assert payload["namespaces"] == ["network", "system"]


def test_a_typo_shows_the_commands_beside_it(monkeypatch):
    from tests.clirun import invoke

    monkeypatch.setattr(esxcli, "command_tree", lambda *a, **k: _TREE)
    result, out = invoke(monkeypatch,
                         ["host", "esxcli", "esxi11", "--", "system", "version", "got"],
                         session=_demo())
    assert result.exit_code == 0, out
    assert "no such command" in out and "get" in out


def test_a_narrow_read_renders_a_table_and_json(monkeypatch):
    from tests.clirun import invoke

    rows = [{"Name": "vmk0", "IPv4Address": "10.0.0.1"},
            {"Name": "vmk1", "IPv4Address": "10.0.0.2"}]
    monkeypatch.setattr(esxcli, "run", lambda *a, **k: rows)
    argv = ["host", "esxcli", "esxi11", "--", "network", "ip", "interface", "ipv4", "get"]
    result, out = invoke(monkeypatch, argv, session=_demo())
    assert result.exit_code == 0, out
    # A table: the two column names share the header row, and both rows are present.
    assert any("Name" in line and "IPv4Address" in line for line in out.splitlines())
    assert "vmk0" in out and "vmk1" in out

    import json
    result, out = invoke(monkeypatch, ["--json", *argv], session=_demo())
    payload = json.loads(out)
    assert payload["result"] == rows
    assert payload["command"] == "network ip interface ipv4 get"


def test_a_wide_list_is_blocks_not_a_truncated_table(monkeypatch):
    from tests.clirun import invoke

    # Two records far too wide for any terminal — twenty thirty-character fields — so the
    # table would be a wall of ellipses. Each becomes its own block instead, led by its id,
    # and nothing is cut.
    rows = [{"Device": name, **{f"Field{i}": "x" * 30 for i in range(20)}}
            for name in ("dev-A", "dev-B")]
    monkeypatch.setattr(esxcli, "run", lambda *a, **k: rows)
    result, out = invoke(monkeypatch,
                         ["host", "esxcli", "esxi11", "--", "storage", "core", "device", "list"],
                         session=_demo())
    assert result.exit_code == 0, out
    assert "…" not in out, "a block layout truncates nothing"
    assert "dev-A" in out and "dev-B" in out, "each record is led by its id"
    assert "Field0" in out and "Field19" in out, "every field is shown, not just the ones that fit"


def test_a_declined_change_runs_nothing(monkeypatch):
    from tests.clirun import invoke

    def refuse(*_a, **_kw):
        raise AssertionError("esxcli.run was called after the confirmation was declined")

    monkeypatch.setattr(esxcli, "command_tree", lambda *a, **k: _TREE)
    monkeypatch.setattr(esxcli, "run", refuse)
    result, _out = invoke(
        monkeypatch,
        ["host", "esxcli", "esxi11", "--", "system", "syslog", "config", "set",
         "--loghost", "udp://x"],
        session=_demo(), answers=[False])
    assert result.exit_code == 6


def test_a_malformed_option_name_is_refused_not_serialized_into_xml():
    """An option name is interpolated raw into the request XML — `<name>value</name>` — so
    it is validated: a real option is letters and digits, and `--a><b` would make the request
    malformed rather than mean anything. Refused with a usage error, because the caller has
    esxcli either way and a clear message beats a confusing fault."""
    from zcli_vsphere.errors import UsageError
    from zcli_vsphere.esxcli import _option_name

    assert _option_name("--ruleset-id") == "rulesetId"
    assert _option_name("-p") == "p"
    for bad in ("--a><b", "--foo&bar", "--", "--1leading"):
        with pytest.raises(UsageError):
            _option_name(bad)
