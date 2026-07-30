"""Sync and deploy logic that can be tested without a vCenter.

The parts worth pinning here are the ones that were wrong first time: name expansion,
property provenance, size parsing, and the folder-path guard.
"""

from __future__ import annotations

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
