"""Sync and deploy logic that can be tested without a vCenter.

The parts worth pinning here are the ones that were wrong first time: name expansion,
property provenance, size parsing, and the folder-path guard.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pytest

from zcli_vsphere import config
from zcli_vsphere.cli.ops_cmds import _parse_size
from zcli_vsphere.cli.sync_cmds import _expand_names, _parse_kv
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit


class _FakeSession:
    """Only what _expand_names touches: existing VM and template names."""

    def __init__(self, names):
        self._names = names

    def cached(self, tag, builder=None):
        if tag in ("vm", "tpl"):
            return [{"name": n, "moref": f"vm-{i}", "path": f"/dc/vm/{n}", "tag": tag}
                    for i, n in enumerate(self._names)]
        return []

    def collect(self, *_a, **_k):
        return []

    def path(self, _ref):
        return ""

    def invalidate(self, *_a):
        return None

    def datacenter_name(self):
        return "dc"


def test_single_name():
    assert _expand_names("web01", 1, None, _FakeSession([])) == ["web01"]


def test_name_pattern_zero_pads():
    names = _expand_names(None, 3, "web{n:02}", _FakeSession([]))
    assert names == ["web01", "web02", "web03"]


def test_name_pattern_without_padding():
    assert _expand_names(None, 2, "box{n}", _FakeSession([])) == ["box1", "box2"]


def test_occupied_names_are_skipped_not_overwritten():
    """The operator asked for N new VMs, not for N specific numbers."""
    session = _FakeSession(["web01", "web03"])
    assert _expand_names(None, 3, "web{n:02}", session) == ["web02", "web04", "web05"]


def test_count_without_pattern_is_an_error():
    with pytest.raises(UsageError) as caught:
        _expand_names(None, 3, None, _FakeSession([]))
    assert "name-pattern" in (caught.value.hint or "")


def test_no_name_at_all_is_an_error():
    with pytest.raises(UsageError):
        _expand_names(None, 1, None, _FakeSession([]))


def test_kv_parsing():
    assert _parse_kv(["a=1", "b=x=y"], "--props") == {"a": "1", "b": "x=y"}
    assert _parse_kv(None, "--props") == {}


def test_kv_without_equals_is_an_error():
    with pytest.raises(UsageError) as caught:
        _parse_kv(["nope"], "--props")
    assert "key=value" in caught.value.message


@pytest.mark.parametrize(
    ("text", "gb"),
    [("80G", 80.0), ("8192M", 8.0), ("2T", 2048.0), ("40", 40.0), ("512M", 0.5), ("80GB", 80.0)],
)
def test_size_parsing(text, gb):
    assert _parse_size(text) == pytest.approx(gb)


def test_bad_size_is_reported():
    with pytest.raises(UsageError):
        _parse_size("large")


def test_folder_path_must_be_under_vm():
    """A template cannot live under /host or /network, and saying so early is cheap."""
    from zcli_vsphere.importer import folder_for

    class _DC:
        name = "dc"
        vmFolder = None

    with pytest.raises(UsageError) as caught:
        folder_for(None, _DC(), "/dc/host/gold")
    assert "VM folders" in caught.value.message

    with pytest.raises(UsageError) as caught:
        folder_for(None, _DC(), "/other/vm/gold")
    assert "must start with" in caught.value.message


def test_progress_maths():
    from zcli_vsphere.importer import Progress

    progress = Progress(total=1000, sent=250)
    assert progress.percent == 25.0
    # Rate and ETA are zero until enough time has passed to measure honestly.
    assert progress.rate == 0.0
    assert progress.eta == 0.0


def test_template_is_local_detection():
    assert config.Template(name="t", url="file:///srv/x.ova").is_local
    assert not config.Template(name="t", url="https://example.com/x.ova").is_local

class _Catalogued:
    """A session whose templates sit wherever the test puts them."""

    def __init__(self, paths, dc="dc1", env_name="lab"):
        from zcli_vsphere.config import Environment

        self.env = Environment(name=env_name, host="vc.invalid", user="u", insecure=True)
        self._rows = [{"moref": f"vm-{n}", "name": name, "path": path, "tag": "tpl",
                       "obj": object()}
                      for n, (name, path) in enumerate(paths.items())]
        self._dc = dc

    def datacenter_name(self):
        return self._dc

    def cached(self, tag, builder=None):
        return self._rows if tag == "tpl" else []

    def path(self, ref):
        return ""


def test_a_template_of_the_same_name_in_another_folder_is_not_ours():
    """Reported from a production vCenter: the manager showed zbox-13.5 as synced to an
    environment the catalog had never synced it to.

    An unrelated template of that name lived under
    `zPodFactory/zPods-lab/components-staging`, built by something else. Matching on the
    name alone, this tool claimed it. Reading that is confusing; acting on it is worse,
    because `unsync` destroys whatever the lookup returns — it would have deleted another
    team's template, with no confirmation naming the path.
    """
    from zcli_vsphere import importer

    ours = "/dc1/vm/zcli-templates"
    session = _Catalogued({"zbox-13.5": "/dc1/vm/zPodFactory/staging/zbox-13.5",
                           "zbox-13.6": f"{ours}/zbox-13.6"})

    assert importer.find_synced(session, "zbox-13.5", folder=ours) is None
    assert importer.find_synced(session, "zbox-13.6", folder=ours) is not None
    # And it says where the one you can see actually is, rather than leaving a bare dash
    # beside a template the operator is looking at in the vSphere client.
    assert importer.elsewhere(session, "zbox-13.5", folder=ours) == [
        "/dc1/vm/zPodFactory/staging/zbox-13.5"]
    assert importer.elsewhere(session, "zbox-13.6", folder=ours) == []


def test_a_prefix_of_the_folder_is_not_the_folder():
    """`/dc1/vm/zcli-templates-old/zbox-13.5` must not pass for the real one, and neither
    must a copy one level deeper — a path check that used `startswith` would take both."""
    from zcli_vsphere import importer

    ours = "/dc1/vm/zcli-templates"
    session = _Catalogued({"zbox-13.5": f"{ours}-old/zbox-13.5"})
    assert importer.find_synced(session, "zbox-13.5", folder=ours) is None

    nested = _Catalogued({"zbox-13.5": f"{ours}/archive/zbox-13.5"})
    assert importer.find_synced(nested, "zbox-13.5", folder=ours) is None


def test_an_unresolvable_folder_falls_back_to_the_name():
    """No config, or a session that cannot name its datacenter. Being unable to read a
    setting must not turn every template into "not synced" — that would offer to re-upload
    a gigabyte over something already there."""
    from zcli_vsphere import importer

    session = _Catalogued({"zbox-13.5": "/dc1/vm/anywhere/zbox-13.5"})
    assert importer.find_synced(session, "zbox-13.5", folder="") is not None
    assert importer.elsewhere(session, "zbox-13.5", folder="") == []


def test_sync_only_refuses_when_the_folder_it_writes_to_already_has_one():  # noqa: D205
    """Reported after the manager was fixed: sync still said "already on cloud:
    zbox-13.5 [F to force-sync]" when the folder it writes to was empty.

    The plan builder was the fifth place asking the question, and it asked it by name
    across the whole inventory. Refusing was the visible half; the invisible half is that
    accepting the offer would have force-synced — which destroys what `replaces` points
    at, and it pointed at a template in somebody else's folder.

    The plan checks the folder it is *actually* writing to, not the configured default:
    the operator may have chosen another one in the placement form, and the only thing an
    import can collide with is a name already in its destination.
    """
    from zcli_vsphere import importer
    from zcli_vsphere.config import Template

    # The real `build_plan`, not a reimplementation of its rule — the first version of
    # this test copied the comparison into itself and passed with the fix reverted.
    class _Session:
        def __init__(self, existing_path):
            self._tpl = [{"name": "zbox-13.5", "path": existing_path, "moref": "vm-1",
                          "tag": "tpl", "obj": object()}]

        def cached(self, tag, builder=None):
            if tag == "tpl":
                return self._tpl
            if tag == "dc":
                return [{"name": "dc1", "moref": "datacenter-1",
                         "obj": SimpleNamespace(name="dc1")}]
            if tag == "cl":
                return [{"name": "cl1", "moref": "domain-c1",
                         "obj": SimpleNamespace(resourcePool=object())}]
            if tag == "ds":
                return [{"name": "ds1", "moref": "datastore-1",
                         "obj": SimpleNamespace(name="ds1")}]
            if tag == "pg":
                return [{"name": "pg1", "moref": "network-1", "obj": object()}]
            return []

        def path(self, _ref):
            return ""

        def datacenter_name(self):
            return "dc1"

    def collide(existing_path: str, writing_to: str):
        session = _Session(existing_path)
        # Only the folder lookup is stubbed: it is the one step that would create a
        # folder on a vCenter, and there is no vCenter here.
        with mock.patch.object(importer, "folder_for", return_value=(object(), True)):
            return importer.build_plan(
                session, Template(name="zbox-13.5", url="file:///x.ova", networks=[]),
                folder_path=writing_to, entity_name="zbox-13.5")

    ours = "/dc1/vm/zcli-templates"

    # The reported case: it is on the vCenter, in another folder, and our folder is empty.
    plan = collide("/dc1/vm/zPodFactory/staging/zbox-13.5", ours)
    assert plan.replaces is None, "sync refused over a template it is not going to touch"
    assert plan.elsewhere == ("/dc1/vm/zPodFactory/staging/zbox-13.5",)

    # A genuine collision still refuses, or sync would silently create a second one.
    plan = collide(f"{ours}/zbox-13.5", ours)
    assert plan.replaces is not None and plan.elsewhere == ()

    # And the destination is what counts, not the default: syncing into the folder the
    # other copy happens to live in is a real collision with it.
    plan = collide("/dc1/vm/zPodFactory/staging/zbox-13.5", "/dc1/vm/zPodFactory/staging")
    assert plan.replaces is not None


def test_the_confirmation_mentions_a_same_named_template_elsewhere():
    """Not a collision and not a refusal — but the operator who knows there is a
    `zbox-13.5` on this vCenter should be told this is a second one before a gigabyte
    moves, rather than discovering it afterwards."""
    from types import SimpleNamespace as N

    from zcli_vsphere.tui.templates import confirm_spec

    plan = N(template=N(name="zbox-13.5", size=2 * 1024**3), entity_name="zbox-13.5",
             folder_path="/dc1/vm/zcli-templates", folder_exists=True,
             datastore=N(name="ds1"), method="direct", replaces=None,
             elsewhere=("/dc1/vm/zPodFactory/staging/zbox-13.5",))

    _title, consequence, details = confirm_spec([plan], "cloud", force=False, problems=[])
    rows = dict(details)
    assert "zPodFactory/staging/zbox-13.5" in rows.get("note", ""), rows
    # It is a note, not a consequence: nothing is going to happen to that template.
    assert "replaces" not in consequence


# ── Sending the files, which is where two verbs got confused ─────────────────


def _upload_probe(monkeypatch, tmp_path, *, create: bool):
    """Run `_put` against a fake lease and record what it did.

    Everything the transport touches is stubbed: the point is the two decisions made
    before a byte moves — how the archive is read, and which verb the host is asked for.
    """
    from types import SimpleNamespace as N

    import httpx

    from zcli_vsphere import importer

    seen: dict = {}

    def member_stream(_template, path, method):
        seen["read_as"] = method
        seen["member"] = path
        yield b"payload"

    class _Client:
        def __init__(self, *_a, **_kw): pass
        def __enter__(self): return self
        def __exit__(self, *_exc): return False

        def request(self, verb, url, content, headers):
            seen["verb"] = verb
            seen["url"] = url
            seen["headers"] = headers
            seen["sent"] = b"".join(content)
            return N(status_code=200, reason_phrase="OK", text="")

    monkeypatch.setattr(importer, "_member_stream", member_stream)
    monkeypatch.setattr(httpx, "Client", _Client)

    template = config.Template(name="zbox", url=f"file://{tmp_path}/zbox.ova")
    plan = N(template=template, method="cache")
    lease = N(HttpNfcLeaseProgress=lambda _pct: None)
    file_item = N(path="zbox-disk-0.vmdk", size=7, create=create, deviceId="k")
    session = N(env=N(host="vcsa"), si=N(_stub=N(cookie="c")))

    importer._put(session, plan, lease, "https://esxi/nfc/x", file_item,
                  importer.Progress(), None, "cache")
    return seen


def test_the_upload_reads_the_archive_the_way_the_plan_said(monkeypatch, tmp_path):
    """`_put` took the transfer method — `cache` or `stream` — and assigned an HTTP verb
    over the top of it, then handed that verb to the reader as the method. Nothing ever
    matched `cache`, so every upload streamed from the source URL: a cached OVA was
    downloaded again for each vCenter while the progress line said `cached locally`, and a
    `file://` template — the OVA `vm export` had just written — died on
    `UnsupportedProtocol: Request URL is missing an 'http://' or 'https://' protocol`
    before a byte moved."""
    seen = _upload_probe(monkeypatch, tmp_path, create=False)
    assert seen["read_as"] == "cache", "the plan said cache; a verb is not a plan"
    assert seen["sent"] == b"payload"


def test_every_file_in_a_lease_is_sent_with_the_verb_the_host_takes(monkeypatch, tmp_path):
    """POST was sent for a file the spec said to create, PUT for one it did not — govmomi's
    mapping inverted, and it survived because every file this tool had sent was a disk that
    `ImportVApp` creates itself. The first ISO found the other half: `HTTP 405 · Cannot POST
    to non-disk files`, with the import holding a lease. PUT with `Overwrite` is what the
    host takes for both."""
    for create in (True, False):
        seen = _upload_probe(monkeypatch, tmp_path, create=create)
        assert seen["verb"] == "PUT", f"create={create} was sent as {seen['verb']}"
        assert seen["headers"]["Overwrite"] == "t"
        assert seen["headers"]["Content-Length"] == "7", "vCenter refuses a chunked upload"


def test_an_ova_on_this_machine_is_local_however_it_was_typed(tmp_path, monkeypatch):
    """`vm export` ends by printing `template add NAME --url <path>`, and `ovf.fetch` reads
    a bare path happily — so that is what people type and what got catalogued. Everything
    downstream asked `url.startswith("file://")`, said no, and handed the path to httpx:
    *Request URL is missing an 'http://' or 'https://' protocol*, at 0%, on an OVA sitting
    on the disk.

    Two halves to the fix, and both are needed: the catalog stores an absolute `file://`
    URI, because an entry is read from wherever the next command is run — and `is_local`
    answers for the entries already written the old way.
    """
    from zcli_vsphere import importer
    from zcli_vsphere.cli.template_cmds import _stored_url

    archive = tmp_path / "zbox-export-test.ova"
    archive.write_bytes(b"not really an OVA")
    monkeypatch.chdir(tmp_path)

    for typed in ("zbox-export-test.ova", str(archive), f"file://{archive}",
                  f"./{archive.name}"):
        assert _stored_url(typed) == archive.as_uri(), typed
        template = config.Template(name="t", url=typed)
        assert template.is_local, typed
        assert importer.cache_path(template) == archive, typed

    remote = "https://cloud.example.com/ova/zbox-13.6.ova"
    assert _stored_url(remote) == remote, "an http URL is left exactly as it was given"
    assert not config.Template(name="t", url=remote).is_local
