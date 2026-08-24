"""Guards for vSphere data sets — the library's refusals, and the CLI's payload shape.

The feature's characteristic failure is silent and in the *success* direction: a data set
written with ``guest=NONE`` accepts the write, reads back correctly from vCenter, prints a
green tick, and delivers nothing to the guest. Several tests here exist only to keep the
warning that catches that from being quietly dropped.

The other half is the wire contract. Data sets are REST-only — there is no such thing in
pyVmomi — so nothing about the request shape is checked by a type at import time, and two
details are easy to get wrong in a way that only a live vCenter would report: the entry
value is a *bare* JSON string body rather than ``{"value": …}``, and the access fields are
called ``host`` and ``guest`` rather than anything more descriptive. Both are asserted
against the recorded request.
"""

from __future__ import annotations

import json as jsonlib
from types import SimpleNamespace as N

import pytest

from zcli_vsphere import datasets
from zcli_vsphere.errors import NotFound, UsageError

pytestmark = pytest.mark.unit

MO = "vm-42"
ROOT = f"/api/vcenter/vm/{MO}/data-sets"


class FakeRest:
    """A vCenter that answers the data set endpoints out of a dict.

    Routes rather than returns a canned answer, so the library's own sequencing — list,
    then info per set, then entries per set — is exercised instead of asserted.
    """

    def __init__(self, sets=None, fail=None):
        self.sets: dict[str, dict] = sets or {}
        self.fail = fail  # (status, payload) forced onto every call
        self.calls: list[tuple] = []

    def request(self, method, path, *, json=None, params=None):
        self.calls.append((method, path, json, params))
        if self.fail is not None:
            return (*self.fail, "")
        rest = path[len(ROOT):].strip("/")
        parts = rest.split("/") if rest else []

        if not parts:
            if method == "POST":
                self.sets[json["name"]] = {"info": dict(json), "entries": {}}
                return 201, json["name"], ""
            return 200, [{"data_set": name, "name": name,
                          "description": item["info"].get("description", "")}
                         for name, item in self.sets.items()], ""

        name = parts[0]
        item = self.sets.get(name)
        if item is None:
            return 404, {"error_type": "NOT_FOUND",
                         "messages": [{"default_message": f"Data set '{name}' not found."}]}, ""

        if len(parts) == 1:
            if method == "DELETE":
                del self.sets[name]
                return 204, None, ""
            if method == "PATCH":
                item["info"].update(json)
                return 204, None, ""
            info = dict(item["info"])
            info["used"] = sum(len(k) + len(v) for k, v in item["entries"].items())
            return 200, info, ""

        if len(parts) == 2:  # .../entries
            return 200, sorted(item["entries"]), ""

        key = parts[2]
        if method == "PUT":
            item["entries"][key] = json
            return 204, None, ""
        if key not in item["entries"]:
            return 404, {"error_type": "NOT_FOUND",
                         "messages": [{"default_message": f"key '{key}' not found."}]}, ""
        if method == "DELETE":
            del item["entries"][key]
            return 204, None, ""
        return 200, item["entries"][key], ""


@pytest.fixture
def fake(monkeypatch):
    client = FakeRest({"com.example.net": {
        "info": {"name": "com.example.net", "description": "edge bootstrap",
                 "host": "READ_WRITE", "guest": "READ_ONLY",
                 "omit_from_snapshot_and_clone": False},
        "entries": {"address": "10.0.0.5/24", "motd": "line one\nline two"}}})
    monkeypatch.setattr(datasets, "client_for", lambda _session: client)
    return client


# ── the wire contract ────────────────────────────────────────────────────────


def test_an_entry_value_is_a_bare_string_body(fake):
    """The metamodel marks ``value`` as ``Body: true``, which means the body *is* the
    string. The obvious guess — ``{"value": …}`` — is rejected by vCenter as unexpected
    input, and there is nothing in Python that would catch it before the round trip."""
    datasets.put(None, MO, "com.example.net", "address", "10.0.0.9/24")
    method, path, body, _ = fake.calls[-1]
    assert (method, path) == ("PUT", f"{ROOT}/com.example.net/entries/address")
    assert body == "10.0.0.9/24", "the value must not be wrapped in an object"
    assert jsonlib.dumps(body) == '"10.0.0.9/24"'


def test_create_sends_the_four_fields_the_api_requires(fake):
    """``host`` and ``guest`` are required on create even though they have defaults here —
    vCenter rejects a spec without them, and it names neither in the complaint."""
    datasets.create(None, MO, "com.example.new", description="d",
                    host="READ_WRITE", guest="READ_ONLY")
    _, path, body, _ = fake.calls[-1]
    assert path == ROOT
    assert set(body) >= {"name", "description", "host", "guest"}
    assert body["guest"] == "READ_ONLY"


def test_values_round_trip_with_newlines_and_punctuation(fake):
    """A data set entry is an opaque string. Anything that quotes, strips or re-encodes it
    on the way through is a bug the guest discovers, not the operator."""
    awkward = 'line one\nline two\n  a="b"; c$d, e|f & g\'h #10 (x)\n'
    datasets.put(None, MO, "com.example.net", "k", awkward)
    assert datasets.get(None, MO, "com.example.net", "k") == awkward


def test_deleting_a_set_forces_past_its_entries(fake):
    """vCenter refuses to delete a non-empty data set without ``force``, with an error
    whose only remedy is a flag the operator was never shown. The confirmation prompt is
    where that decision belongs."""
    datasets.delete_set(None, MO, "com.example.net")
    _, _, _, params = fake.calls[-1]
    assert params == {"force": "true"}


# ── refusals ─────────────────────────────────────────────────────────────────


def test_a_misspelt_access_level_is_refused_here(fake):
    with pytest.raises(UsageError) as caught:
        datasets.create(None, MO, "x", host="READ_WRITE", guest="READONLY")
    assert "READONLY" in str(caught.value)
    assert not [c for c in fake.calls if c[0] == "POST"], "nothing should reach vCenter"


@pytest.mark.parametrize(
    ("kwargs", "word"),
    [({"key": "k" * (datasets.MAX_KEY + 1)}, "key"),
     ({"value": "v" * (datasets.MAX_VALUE + 1)}, "value"),
     ({"description": "d" * (datasets.MAX_DESCRIPTION + 1)}, "description")],
)
def test_oversized_fields_are_named_rather_than_sent(kwargs, word):
    """vCenter's own complaint gives a byte count and not the name of the field, which on a
    command with three strings in it is a guess."""
    with pytest.raises(UsageError) as caught:
        datasets._validate(**kwargs)
    assert word in str(caught.value)


def test_size_limits_are_counted_in_bytes_not_characters():
    """A description of accented characters is twice its length in *bytes*. Counting
    characters would let it through to a 400 nobody could explain."""
    with pytest.raises(UsageError):
        datasets._validate(description="é" * (datasets.MAX_DESCRIPTION // 2 + 1))


@pytest.mark.parametrize("field", ["key", "value", "description"])
def test_the_limits_are_inclusive_because_that_is_what_vcenter_does(field):
    """Bisected against a live vCenter (8.0.3 build 25413364): 4096, 1048576 and 4096 are
    each *accepted*, and one more byte is refused. An off-by-one here would refuse a value
    vCenter takes, which is a limit invented on the operator's behalf — and there is nothing
    in the API's answer that would ever reveal it, because the 400 for an oversized value
    and the message this tool prints instead say different things.
    """
    limit = getattr(datasets, f"MAX_{field.upper()}")
    datasets._validate(**{field: "x" * limit})            # exactly the ceiling: fine
    with pytest.raises(UsageError):
        datasets._validate(**{field: "x" * (limit + 1)})  # one over: named, not sent


def test_the_description_limit_is_the_measured_one_not_the_documented_one():
    """The metamodel documents 1024 and vCenter accepts 4096. This tool refused a 2000-byte
    description that would have been written — the failure nobody reports, because it looks
    like the tool being careful."""
    assert datasets.MAX_DESCRIPTION == 4096
    datasets._validate(description="d" * 2000)


def test_an_old_vcenter_says_so_instead_of_failing_obscurely(monkeypatch):
    """A vCenter without the feature does not route the path at all. Since the VM was
    resolved through the inventory before we got here, a 404 on the *collection* is the
    feature missing rather than the VM — and the operator needs the version, not a 404."""
    monkeypatch.setattr(datasets, "client_for", lambda _s: FakeRest(fail=(404, None)))
    with pytest.raises(UsageError) as caught:
        datasets.names(None, MO)
    assert "does not support data sets" in str(caught.value)
    assert "8.0 U2" in (caught.value.hint or "")


def test_an_old_virtual_machine_is_told_apart_from_an_old_vcenter(monkeypatch):
    """vCenter answers UNSUPPORTED for both an ESXi host and a VM that are too old, with
    one sentence — "The operation is not supported." — that names neither."""
    monkeypatch.setattr(datasets, "client_for", lambda _s: FakeRest(
        fail=(400, {"error_type": "UNSUPPORTED",
                    "messages": [{"default_message": "The operation is not supported."}]})))
    with pytest.raises(UsageError) as caught:
        datasets.names(None, MO)
    assert "hardware" in (caught.value.detail or "")
    assert str(datasets.MIN_HARDWARE) in (caught.value.detail or "")


def test_a_denial_names_the_missing_privilege(monkeypatch):
    """vCenter puts the privilege in the error's ``args`` rather than its sentence, so the
    default rendering loses the one word the operator needs to raise a ticket with."""
    monkeypatch.setattr(datasets, "client_for", lambda _s: FakeRest(
        fail=(403, {"error_type": "UNAUTHORIZED",
                    "messages": [{"default_message": "denied", "args": [
                        "object: vm-42 privileges: VirtualMachine.DataSets.DataSetList"]}]})))
    with pytest.raises(UsageError) as caught:
        datasets.names(None, MO)
    assert "VirtualMachine.DataSets.DataSetList" in (caught.value.detail or "")


def test_a_missing_key_is_not_found_rather_than_empty(fake):
    with pytest.raises(NotFound):
        datasets.get(None, MO, "com.example.net", "nosuch")


# ── the guest-blind warning ──────────────────────────────────────────────────


def test_guest_none_is_reported_as_blind(fake):
    """The whole point of the feature is the guest reading it. `READ_WRITE` is *more* than
    readable, so a truth test on the string is the wrong check — this is why the condition
    has a function of its own."""
    fake.sets["com.example.secret"] = {
        "info": {"name": "com.example.secret", "description": "", "host": "READ_WRITE",
                 "guest": "NONE", "omit_from_snapshot_and_clone": False}, "entries": {}}
    found = datasets.sets(None, MO)
    assert datasets.guest_blind(found) == ["com.example.secret"]
    assert [item.name for item in found if item.guest_readable] == ["com.example.net"]


def test_read_write_counts_as_guest_readable():
    assert datasets.DataSet(name="x", guest="READ_WRITE").guest_readable
    assert datasets.DataSet(name="x", guest="READ_ONLY").guest_readable
    assert not datasets.DataSet(name="x", guest="NONE").guest_readable


def test_ensure_defaults_the_guest_to_readable(fake):
    """The default that makes the feature work at all. A data set created with the API's
    own defaults would be useless and look fine."""
    item, what = datasets.ensure(None, MO, "com.example.fresh")
    assert what == "created"
    assert item.guest == "READ_ONLY" and item.host == "READ_WRITE"


def test_ensure_corrects_an_existing_set_when_told_to(fake):
    """The same command that creates one correctly has to be able to fix one that is
    wrong — otherwise the remedy for a blind data set is to delete and recreate it."""
    fake.sets["com.example.net"]["info"]["guest"] = "NONE"
    item, what = datasets.ensure(None, MO, "com.example.net", guest="READ_ONLY")
    assert item.guest == "READ_ONLY"
    assert "guest" in what


# ── the CLI ──────────────────────────────────────────────────────────────────


def run(monkeypatch, argv, *, answers=None, client=None, stdin=None):
    """Invoke the CLI as the console script does, against a stubbed vCenter.

    `stdin` is what a pipe would carry — the shape a CI job uses to feed a bundle in, and
    the only way to test `-` as a source without a file standing in for the pipe.
    """
    import typer
    from typer.testing import CliRunner

    from zcli_vsphere import inventory
    from zcli_vsphere.cli import Ctx, main

    row = {"name": "guestset01", "moref": MO, "path": "/dc/vm/guestset01", "tag": "vm",
           "obj": N(name="guestset01")}
    monkeypatch.setattr(Ctx, "session", lambda self, name=None: N(env=N(name="cloud")))
    monkeypatch.setattr(inventory, "resolve_one", lambda s, ref, tag: row)
    monkeypatch.setattr(inventory, "resolve", lambda s, ref, tag, many=False: [row])
    monkeypatch.setattr(datasets, "client_for", lambda _s: client)

    replies = list(answers or [])
    monkeypatch.setattr(typer, "confirm",
                        lambda *a, **kw: replies.pop(0) if replies else False)
    monkeypatch.setattr("sys.argv", ["zcli-vsphere", *argv])

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        main()

    return CliRunner().invoke(wrapper, [], input=stdin)


@pytest.fixture
def stub():
    """Named after the CLI's own default, so every command below exercises the path an
    operator takes when they do not pass ``--dataset`` — which is most of them."""
    return FakeRest({datasets.DEFAULT_SET: {
        "info": {"name": datasets.DEFAULT_SET, "description": "edge bootstrap",
                 "host": "READ_WRITE", "guest": "READ_ONLY",
                 "omit_from_snapshot_and_clone": False},
        "entries": {"address": "10.0.0.5/24", "motd": "line one\nline two"}}})


def test_json_carries_identity_and_values_rather_than_drawings(monkeypatch, stub):
    """The `--json` contract: a program reading this gets numbers as numbers and booleans
    as booleans, and can tell which VM answered without having asked."""
    result = run(monkeypatch, ["vm", "guest", "list", "guestset01", "--json"], client=stub)
    payload = jsonlib.loads(result.stdout)

    assert payload["vm"] == "guestset01" and payload["moref"] == MO
    item = payload["datasets"][0]
    assert isinstance(item["used_bytes"], int)
    assert item["guest_readable"] is True
    assert item["guest_access"] == "READ_ONLY"

    drawings = set("█░▁▂▃▄▅▆▇●○✓✗↑—│┤┬─╭╮╰╯▸⚠")
    for value in jsonlib.dumps(payload).split('"'):
        assert not set(value) & drawings, f"a drawing reached the payload: {value!r}"


def test_get_prints_the_value_and_nothing_else(monkeypatch, stub):
    """`ADDR=$(zcli-vsphere vm guest get …)` is the point of the command, so a heading, a
    border or a colour code in this output would all be the same bug."""
    result = run(monkeypatch, ["vm", "guest", "get", "guestset01", "address"], client=stub)
    assert result.stdout == "10.0.0.5/24\n"


def test_get_does_not_add_a_second_newline(monkeypatch, stub):
    """A value read from a file ends in a newline; `print` would add another, and the byte
    count would then disagree with what `--json` reports."""
    stub.sets[datasets.DEFAULT_SET]["entries"]["motd"] = "one\ntwo\n"
    result = run(monkeypatch, ["vm", "guest", "get", "guestset01", "motd"], client=stub)
    assert result.stdout == "one\ntwo\n"


def test_a_multi_line_value_is_never_truncated(monkeypatch, stub):
    """The standing rule, on the column most likely to break it. Every line of the value
    has to survive into the table."""
    stub.sets[datasets.DEFAULT_SET]["entries"]["motd"] = "alpha\nbravo\ncharlie"
    result = run(monkeypatch, ["vm", "guest", "get-all", "guestset01"], client=stub)
    for word in ("alpha", "bravo", "charlie"):
        assert word in result.stdout
    assert "…" not in result.stdout


def test_delete_does_nothing_when_the_operator_declines(monkeypatch, stub):
    """A confirmation that stops asking is invisible: the command still reports success and
    destroys something nobody agreed to."""
    result = run(monkeypatch, ["vm", "guest", "delete", "guestset01", "address"],
                 answers=[False], client=stub)
    assert result.exit_code == 6
    assert "address" in stub.sets[datasets.DEFAULT_SET]["entries"], "the entry was deleted anyway"


def test_delete_of_a_whole_set_confirms_too(monkeypatch, stub):
    result = run(monkeypatch, ["vm", "guest", "delete", "guestset01"], answers=[False],
                 client=stub)
    assert result.exit_code == 6
    assert datasets.DEFAULT_SET in stub.sets


def test_dry_run_changes_nothing_and_says_so(monkeypatch, stub):
    result = run(monkeypatch, ["vm", "guest", "delete", "guestset01", "address", "--dry-run"],
                 client=stub)
    assert result.exit_code == 0
    assert "nothing was changed" in result.stdout
    assert "address" in stub.sets[datasets.DEFAULT_SET]["entries"]
    assert not [c for c in stub.calls if c[0] == "DELETE"]


def test_set_dry_run_writes_nothing(monkeypatch, stub):
    result = run(monkeypatch, ["vm", "guest", "set", "guestset01", "k", "v", "--dry-run"],
                 client=stub)
    assert result.exit_code == 0
    assert not [c for c in stub.calls if c[0] in ("PUT", "POST")]


def test_setting_into_a_blind_data_set_warns(monkeypatch, stub):
    """The failure the whole feature is prone to: vCenter accepts everything and the guest
    sees nothing. If this warning goes, the command reports pure success for a write that
    cannot be read."""
    stub.sets[datasets.DEFAULT_SET]["info"]["guest"] = "NONE"
    result = run(monkeypatch, ["vm", "guest", "set", "guestset01", "k", "v",
                               "--dataset", datasets.DEFAULT_SET], client=stub)
    assert result.exit_code == 0
    assert "guest access is NONE" in result.stdout
    assert "--guest-access READ_ONLY" in result.stdout


def test_set_refuses_a_value_given_twice(monkeypatch, stub, tmp_path):
    path = tmp_path / "v.txt"
    path.write_text("from the file")
    result = run(monkeypatch, ["vm", "guest", "set", "guestset01", "k", "inline",
                               "--from-file", str(path)], client=stub)
    assert result.exit_code == 2


def test_set_reads_a_value_from_a_file_whole(monkeypatch, stub, tmp_path):
    """A file is how a multi-line value gets here, and a stripped trailing newline is a
    difference the guest would see."""
    path = tmp_path / "v.txt"
    path.write_text("line one\nline two\n")
    result = run(monkeypatch, ["vm", "guest", "set", "guestset01", "motd",
                               "--from-file", str(path), "--dataset", datasets.DEFAULT_SET],
                 client=stub)
    assert result.exit_code == 0
    assert stub.sets[datasets.DEFAULT_SET]["entries"]["motd"] == "line one\nline two\n"


# ── setting many keys at once ────────────────────────────────────────────────
#
# The feature exists for configuring a machine that has no network, and that is never one
# key: an address without a gateway is worse than nothing, because it looks configured.
# So the bundle is the unit, and these guard the two things that follow from it — a bundle
# is validated whole before any of it is sent, and a bundle that fails part-way says
# exactly where it stopped.


def test_a_bundle_is_written_key_by_key_in_the_order_given(monkeypatch, stub):
    """There is no batch call — `entries.set` takes one key — so the only thing this can
    promise about the order is the one the operator wrote."""
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--set", "address=10.0.0.5/24",
                               "--set", "gateway=10.0.0.1",
                               "--set", "hostname=edge01"], client=stub)
    assert result.exit_code == 0
    written = [path.rsplit("/", 1)[-1] for method, path, _b, _p in stub.calls
               if method == "PUT"]
    assert written == ["address", "gateway", "hostname"]
    assert stub.sets[datasets.DEFAULT_SET]["entries"]["gateway"] == "10.0.0.1"


def test_a_value_may_contain_the_separator(monkeypatch, stub):
    """`--set` splits on the first `=` only, or a URL with a query string is a parse
    error rather than a value."""
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--set", "url=https://example/x?a=b&c=d"], client=stub)
    assert result.exit_code == 0
    assert stub.sets[datasets.DEFAULT_SET]["entries"]["url"] == "https://example/x?a=b&c=d"


def test_a_multi_line_value_survives_a_json_bundle(monkeypatch, stub, tmp_path):
    """An SSH public key and a small config blob are what a bundle carries beside the
    addresses, and JSON is the only one of the three sources that can hold them."""
    blob = "ssh-ed25519 AAAA...\n# second line\n"
    path = tmp_path / "net.json"
    path.write_text(jsonlib.dumps({"authorized_keys": blob, "hostname": "edge01"}))
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--from-json", str(path)], client=stub)
    assert result.exit_code == 0
    assert stub.sets[datasets.DEFAULT_SET]["entries"]["authorized_keys"] == blob


def test_a_json_number_is_refused_by_name_rather_than_coerced(monkeypatch, stub, tmp_path):
    """`{"vlan": 100}` is written by somebody who believes vCenter stores integers. Writing
    `"100"` for them would work today and make the guest's comparison a coincidence."""
    path = tmp_path / "net.json"
    path.write_text(jsonlib.dumps({"address": "10.0.0.5", "vlan": 100}))
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--from-json", str(path)], client=stub)
    assert result.exit_code == 2
    assert "vlan" in result.output and "number" in result.output
    assert not [c for c in stub.calls if c[0] == "PUT"], "it wrote the good keys anyway"


def test_a_nested_object_is_refused_the_same_way(monkeypatch, stub, tmp_path):
    path = tmp_path / "net.json"
    path.write_text(jsonlib.dumps({"net": {"address": "10.0.0.5"}}))
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--from-json", str(path)], client=stub)
    assert result.exit_code == 2
    assert "net" in result.output and "object" in result.output


def test_a_bundle_arrives_on_stdin(monkeypatch, stub):
    """The CI shape: something upstream emits JSON and this consumes it, with no file in
    between and no command line to build."""
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01", "--from-json", "-"],
                 client=stub, stdin=jsonlib.dumps({"address": "10.0.0.7/24"}))
    assert result.exit_code == 0, result.output
    assert stub.sets[datasets.DEFAULT_SET]["entries"]["address"] == "10.0.0.7/24"


def test_an_env_file_is_read_as_key_and_value(monkeypatch, stub, tmp_path):
    """Comments and blank lines are skipped; quotes are not, because this is not a shell
    and stripping them would hand the guest a value nobody wrote."""
    path = tmp_path / "bootstrap.env"
    path.write_text("# the edge\n\naddress=10.0.0.5/24\nmotd=\"quoted\"\n")
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--from-env-file", str(path)], client=stub)
    assert result.exit_code == 0
    entries = stub.sets[datasets.DEFAULT_SET]["entries"]
    assert entries["address"] == "10.0.0.5/24"
    assert entries["motd"] == '"quoted"'


def test_a_command_line_override_beats_the_file_it_came_with(monkeypatch, stub, tmp_path):
    """The invocation this ordering exists for: one bundle, one machine's worth of
    difference, and no second file."""
    path = tmp_path / "base.json"
    path.write_text(jsonlib.dumps({"hostname": "edge00", "gateway": "10.0.0.1"}))
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--from-json", str(path), "--set", "hostname=edge07"],
                 client=stub)
    assert result.exit_code == 0
    entries = stub.sets[datasets.DEFAULT_SET]["entries"]
    assert entries["hostname"] == "edge07" and entries["gateway"] == "10.0.0.1"
    # ...and the override does not reorder the bundle around itself.
    assert [p.rsplit("/", 1)[-1] for m, p, _b, _q in stub.calls if m == "PUT"] == [
        "hostname", "gateway"]


def test_the_same_key_twice_is_written_once_with_the_last_value(monkeypatch, stub):
    """One rule everywhere: last wins, within a source as well as across two. The guard is
    that it is *one* write — writing the key twice would leave the entry's history
    depending on the order two round trips happened to complete in."""
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--set", "address=10.0.0.5", "--set", "address=10.0.0.6"],
                 client=stub)
    assert result.exit_code == 0
    assert [p for m, p, _b, _q in stub.calls if m == "PUT"] == [
        f"{ROOT}/{datasets.DEFAULT_SET}/entries/address"]
    assert stub.sets[datasets.DEFAULT_SET]["entries"]["address"] == "10.0.0.6"


def test_an_oversized_value_stops_the_bundle_before_the_first_round_trip(monkeypatch, stub):
    """The reason a bundle is checked whole: found on the sixth key, five are already
    written and the data set reads as complete to a guest booting against it."""
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--set", "address=10.0.0.5",
                               "--set", "blob=" + "x" * (datasets.MAX_VALUE + 1)],
                 client=stub)
    assert result.exit_code == 2
    assert not [c for c in stub.calls if c[0] == "PUT"]
    assert "address" not in stub.sets[datasets.DEFAULT_SET]["entries"] or \
        stub.sets[datasets.DEFAULT_SET]["entries"]["address"] == "10.0.0.5/24"


def test_a_refusal_stops_the_run_and_names_what_never_went(monkeypatch, stub):
    """The half-written set is the failure mode. vCenter refuses the second key; the third
    must be reported as never attempted rather than quietly missing, and the command must
    exit non-zero so a CI job does not go on to boot the appliance."""
    original = stub.request
    refused = {"error_type": "INVALID_ARGUMENT",
               "messages": [{"default_message": "The data set is full."}]}

    def flaky(method, path, *, json=None, params=None):
        if method == "PUT" and path.endswith("/gateway"):
            stub.calls.append((method, path, json, params))
            return 400, refused, ""
        return original(method, path, json=json, params=params)

    monkeypatch.setattr(stub, "request", flaky)
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--set", "address=10.0.0.5/24",
                               "--set", "gateway=10.0.0.1",
                               "--set", "hostname=edge01"], client=stub)

    assert result.exit_code != 0
    assert "The data set is full." in result.output
    assert "hostname" in result.output and "not attempted" in result.output
    assert "hostname" not in stub.sets[datasets.DEFAULT_SET]["entries"], (
        "it carried on past the refusal")
    assert stub.sets[datasets.DEFAULT_SET]["entries"]["address"] == "10.0.0.5/24"


def test_set_all_json_reports_every_key_and_what_became_of_it(monkeypatch, stub):
    """A program that pipes a bundle in has to be able to read back which keys landed —
    a tally of "4 of 6" does not say which four."""
    result = run(monkeypatch, ["--json", "vm", "guest", "set-all", "guestset01",
                               "--set", "address=10.0.0.5/24", "--set", "gateway=10.0.0.1"],
                 client=stub)
    payload = jsonlib.loads(result.stdout)
    assert payload["vm"] == "guestset01" and payload["written"] == 2
    assert [r["key"] for r in payload["results"]] == ["address", "gateway"]
    assert all(r["written"] is True and r["error"] is None for r in payload["results"])
    assert payload["results"][0]["bytes"] == len("10.0.0.5/24")


def test_set_all_dry_run_sends_nothing_and_shows_the_plan(monkeypatch, stub):
    """A bundle is usually built by something else, so this is the only way to read back
    what that thing produced before it lands on a machine nobody can reach."""
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01", "--dry-run",
                               "--set", "address=10.0.0.5/24",
                               "--set", "authorized_keys=ssh-ed25519 AAAA\nsecond line"],
                 client=stub)
    assert result.exit_code == 0
    assert not [c for c in stub.calls if c[0] in ("PUT", "POST")]
    assert "nothing was changed" in result.output
    assert "address" in result.output and "authorized_keys" in result.output
    # A multi-line value that arrived as one line is what this plan is read to catch.
    assert "+1 more line" in result.output


def test_set_all_into_a_blind_data_set_warns_like_set_does(monkeypatch, stub):
    """The same failure, and it is worse in bulk: a whole configuration written, accepted,
    read back, and invisible to the guest it was written for."""
    stub.sets[datasets.DEFAULT_SET]["info"]["guest"] = "NONE"
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--set", "address=10.0.0.5"], client=stub)
    assert result.exit_code == 0
    assert "guest access is NONE" in result.output
    assert "--guest-access READ_ONLY" in result.output


def test_set_all_with_no_source_says_so(monkeypatch, stub):
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01"], client=stub)
    assert result.exit_code == 2
    assert "nothing to set" in result.output


def test_only_one_source_may_read_stdin(monkeypatch, stub):
    """Both would consume the same pipe and the second would get an empty string, which
    reads as "the file was empty" rather than as the mistake it is."""
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01",
                               "--from-json", "-", "--from-env-file", "-"],
                 client=stub, stdin="{}")
    assert result.exit_code == 2
    assert "stdin" in result.output


def test_a_bundle_never_truncates_a_key_or_a_value(monkeypatch, stub):
    """The standing rule, on a table that is new. A data set key can be long, and the
    column is measured over the keys in the bundle rather than a number chosen here."""
    long_key = "interfaces.eth0.ipv4.address.primary"
    result = run(monkeypatch, ["vm", "guest", "set-all", "guestset01", "--dry-run",
                               "--set", f"{long_key}=10.0.0.5/24", "--set", "a=1"],
                 client=stub)
    assert long_key in result.output
    assert "…" not in result.output


# ── on the VM page ───────────────────────────────────────────────────────────────────


def _fake_sets():
    from zcli_vsphere.datasets import DataSet

    return [
        DataSet(name="com.zpod.fw", description="packet filter, applied at boot",
                guest="READ_ONLY", used=412, keys=["rule.ssh", "rule.https"]),
        DataSet(name="com.zpod.secret", description="", guest="NONE", used=64,
                keys=["token"]),
    ]


# No TUI snapshot for this section, and the reason is worth stating rather than leaving as
# a gap somebody adds one to fill: the demo fixture carries no managed objects at all, and
# every section gated on one — `OVF PROPERTIES` beside this one, the storage detail rows —
# is invisible in every screen picture the suite takes. What renders these rows is tested
# here, and the live suite's `test_both_surfaces_carry_the_same_sections` is what sees them
# drawn against a real vCenter.


def test_the_vm_page_lists_the_data_sets_it_has(monkeypatch):
    """Read-only, and on the page rather than in a pane.

    Data sets are driven from the command line by decision — the feature exists to be used
    by something that is not a person. *Listing* them is the other question: a VM carrying
    one is configured by something invisible from anywhere else on the page, and "there is
    something here" is what a detail page owes a reader.
    """
    from zcli_vsphere import datasets, pageview

    monkeypatch.setattr(datasets, "sets", lambda session, moref, **kw: _fake_sets())
    rows = pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=object())

    labels = [label for label, _v, _s in rows if label]
    assert labels == ["com.zpod.fw", "com.zpod.secret"], "one row per data set, in order"

    text = " ".join(str(value) for _l, value, _s in rows)
    assert "2 keys" in text and "1 key" in text, "the count is pluralised"
    assert "packet filter, applied at boot" in text, "the description is a continuation line"
    assert "read only" in text and "none" in text, "the guest's access is on every row"


def test_the_page_shows_each_key_and_its_value(monkeypatch):
    """Reported: the section looked right and said nothing a reader wanted.

    A name, a key *count*, a size and an access word — everything about a data set except
    what is in it. The keys cost nothing extra (`datasets.sets` already asks for them), so
    a page that had them and printed `4 keys` was withholding what it had.

    Values are one GET each — the API has no batch read — so they are budgeted rather than
    unbounded, and a key whose value was not read still gets its row.
    """
    from zcli_vsphere import datasets, pageview

    entries = {("com.zpod.fw", "rule.ssh"): "allow 22 from 10.60.0.0/16",
               ("com.zpod.fw", "rule.https"): "allow 443 from any",
               ("com.zpod.secret", "token"): "41"}
    read: list = []

    monkeypatch.setattr(datasets, "sets", lambda session, moref, **kw: _fake_sets())
    monkeypatch.setattr(pageview, "datasets_value",
                        lambda session, moref, name, key:
                        read.append((name, key)) or entries[(name, key)])

    rows = pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=object())
    text = "\n".join(str(value) for _l, value, _s in rows)

    assert "rule.ssh" in text and "allow 22 from 10.60.0.0/16" in text, "key and value"
    assert "rule.https" in text and "allow 443 from any" in text
    assert "token" in text and "41" in text, "and the second set's key too"
    assert len(read) == 3, f"one read per key, and no more: {read}"


def test_a_data_set_page_spends_a_fixed_number_of_round_trips(monkeypatch):
    """Each value is its own GET. A VM somebody has been scripting against can hold plenty,
    and a detail page that turns one keystroke into forty round trips is a page that hangs.

    The keys still draw — knowing `magic_token` is set is most of what the section is for —
    and the ones past the per-set cap become a count and the command that prints them all.
    """
    from zcli_vsphere import datasets, pageview

    many = datasets.DataSet(name="com.zpod.many", guest="READ_ONLY",
                            keys=[f"key{n:02d}" for n in range(40)])
    read: list = []
    monkeypatch.setattr(datasets, "sets", lambda session, moref, **kw: [many] * 6)
    monkeypatch.setattr(pageview, "datasets_value",
                        lambda session, moref, name, key: read.append(key) or "x")

    rows = pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=object())
    text = "\n".join(str(value) for _l, value, _s in rows)

    assert len(read) <= pageview.DATASET_VALUES_READ, f"{len(read)} round trips"
    # Six sets of eight keys drawn: the budget runs out part way, and the rest still show.
    drawn = sum(1 for line in text.splitlines() if "key0" in line or "key1" in line)
    assert drawn == 6 * pageview.DATASET_KEYS_SHOWN, drawn
    assert "32 more" in text and "vm guest get-all" in text, (
        "the keys past the cap are counted, with the command that prints them")


def test_a_data_set_value_is_one_line_and_a_key_that_will_not_read_is_a_dash(monkeypatch):
    """Data sets hold whatever a script put in them, which on this lab includes a PEM
    block. Rendered faithfully that is a certificate down the middle of a detail page."""
    from zcli_vsphere import datasets, pageview

    one = datasets.DataSet(name="com.zpod.pem", guest="READ_ONLY", keys=["cert", "gone"])
    pem = "-----BEGIN CERTIFICATE-----\n" + ("MIIB" * 40) + "\n-----END CERTIFICATE-----"

    def value(session, moref, name, key):
        if key == "gone":
            raise RuntimeError("vCenter said no")
        return pem

    monkeypatch.setattr(datasets, "sets", lambda session, moref, **kw: [one])
    monkeypatch.setattr(pageview, "datasets_value", value)

    rows = pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=object())
    lines = [str(value) for _l, value, _s in rows]

    cert = next(line for line in lines if "cert" in line)
    assert "\n" not in cert, "a multi-line value took the page with it"
    assert cert.rstrip().endswith("…"), "cut without a marker reads as the whole value"
    assert len(cert.strip()) < len(pem)

    # One key vCenter refuses is one dash, not a section that failed.
    assert any("gone" in line and "—" in line for line in lines)


def test_the_page_says_which_data_sets_the_guest_cannot_read(monkeypatch):
    """The failure that looks like success: a set written at `NONE` reads back correctly
    from vCenter, prints a tick, and is refused every entry inside the guest."""
    from zcli_vsphere import datasets, pageview

    monkeypatch.setattr(datasets, "sets", lambda session, moref, **kw: _fake_sets())
    rows = pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=object())

    warning = " ".join(str(value) for _l, value, _s in rows)
    assert "com.zpod.secret" in warning and "cannot read" in warning
    assert "com.zpod.fw" not in warning.split("cannot read")[1], (
        "a readable set is not named in the warning")


def test_the_data_sets_section_is_absent_rather_than_broken(monkeypatch):
    """Three ways it legitimately has nothing to say, and none of them is a page failure.

    The first paint is the content that costs no round trip, so a page being built without
    its object must not reach for the network — which is the same gate the OVF properties
    above it use.
    """
    from zcli_vsphere import datasets, pageview

    called = []
    monkeypatch.setattr(datasets, "sets",
                        lambda session, moref, **kw: called.append(moref) or [])

    assert pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=None) == []
    assert not called, "the fast pass must not make a REST call"

    assert pageview.vm_dataset_rows(None, {"moref": "vm-1"}, vm=object()) == []
    assert pageview.vm_dataset_rows(object(), {}, vm=object()) == []
    assert pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=object()) == [], (
        "a VM with no data sets gets no section at all")

    def refuse(session, moref, **kw):
        raise RuntimeError("this vCenter has never heard of data sets")

    monkeypatch.setattr(datasets, "sets", refuse)
    assert pageview.vm_dataset_rows(object(), {"moref": "vm-1"}, vm=object()) == [], (
        "an older vCenter is a section that is absent, not a page that failed")
