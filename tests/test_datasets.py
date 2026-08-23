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
    """A description of 600 accented characters is over the 1024-*byte* limit. Counting
    characters would let it through to a 400 nobody could explain."""
    with pytest.raises(UsageError):
        datasets._validate(description="é" * (datasets.MAX_DESCRIPTION // 2 + 1))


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


def run(monkeypatch, argv, *, answers=None, client=None):
    """Invoke the CLI as the console script does, against a stubbed vCenter."""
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

    return CliRunner().invoke(wrapper, [])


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
