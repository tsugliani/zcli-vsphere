"""What the export and the import do when the transfer goes wrong.

The recorded estate cannot answer this. It never returns a fault, never times out, never
says the device is in use — so every command that moves bytes over an NFC lease was tested
only along the path where nothing fails, which is the path that was never the problem. Four
faults were found in `vm export` by running it against a real vCenter; none of them would
have been found by a test of the happy path, and none of *these* need a vCenter at all.

The stubs are deliberately thin. What is asserted is not the wording of a message but the
things that decide whether an operator is left with a mess:

* the **lease is aborted** on every exit path, because vCenter keeps a half-built VM or a
  half-read machine until something tells it not to;
* the **fault text survives** — vCenter's own sentence is the useful part, and a traceback
  is not;
* a **partial archive is not left behind** wearing the name of a finished one;
* the failure is a `TaskFailed`, which is exit 5, rather than whatever the transport raised.
"""

from __future__ import annotations

import tarfile
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pyVmomi import vim

from zcli_vsphere import config, importer, ovf, vapps
from zcli_vsphere.errors import Aborted, TaskFailed

pytestmark = pytest.mark.unit


# ── the lease, as little of it as the code touches ───────────────────────────


class FakeLease:
    """An `HttpNfcLease` that records what was done to it.

    `state` is a plain attribute so a test can put the lease in `error` the way vCenter
    does — asynchronously, while the caller is looking somewhere else.
    """

    def __init__(self, device_urls=(), *, state=vim.HttpNfcLease.State.ready, error=None):
        self.state = state
        self.error = error
        self.aborted = False
        self.completed = False
        self.progress: list[int] = []
        self.info = SimpleNamespace(
            deviceUrl=list(device_urls),
            totalDiskCapacityInKB=64 * 1024,
            entity=SimpleNamespace(name="imported", MarkAsTemplate=lambda: None),
        )

    def HttpNfcLeaseAbort(self):        # noqa: N802 - vSphere's own spelling
        self.aborted = True
        self.state = vim.HttpNfcLease.State.error

    def HttpNfcLeaseComplete(self):     # noqa: N802
        self.completed = True

    def HttpNfcLeaseProgress(self, percent):  # noqa: N802
        self.progress.append(percent)


def a_disk(key="/vm-1/SCSIController0:0", url="https://esxi/nfc/x/disk-0.vmdk"):
    return SimpleNamespace(disk=True, key=key, targetId="disk-0.vmdk", fileSize=None, url=url)


def a_vm(moid="vm-1", capacity=64 * 1024**2):
    disk = vim.vm.device.VirtualDisk()
    disk.capacityInBytes = capacity
    return SimpleNamespace(
        _moId=moid, name="machine",
        runtime=SimpleNamespace(powerState="poweredOff"),
        config=SimpleNamespace(hardware=SimpleNamespace(device=[disk])),
    )


def a_session(descriptor="<Envelope/>", errors=None):
    def create_descriptor(obj, cdp):
        return SimpleNamespace(error=errors, ovfDescriptor=descriptor)

    return SimpleNamespace(content=SimpleNamespace(
        ovfManager=SimpleNamespace(CreateDescriptor=create_descriptor)))


# ── export ───────────────────────────────────────────────────────────────────


def test_a_lease_that_never_becomes_ready_is_not_transferred_from(monkeypatch, tmp_path):
    """vCenter refuses the export *after* handing back a lease — no disk is read, and the
    fault it gives is the whole of what the operator needs."""
    lease = FakeLease([a_disk()], state=vim.HttpNfcLease.State.error,
                      error=SimpleNamespace(msg="Insufficient permissions"))
    entity = a_vm()
    entity.ExportVm = lambda: lease

    fetched = []
    monkeypatch.setattr(vapps, "_fetch", lambda *a, **k: fetched.append(a) or (0, ""))

    with pytest.raises(TaskFailed) as caught:
        vapps.export(a_session(), entity, tmp_path / "x.ova")

    assert "Insufficient permissions" in (caught.value.detail or "")
    assert not fetched, "a lease that is not ready must not be read from"
    assert not (tmp_path / "x.ova").exists(), "nothing was transferred, so nothing is written"


def test_a_disk_that_fails_mid_transfer_aborts_the_lease(monkeypatch, tmp_path):
    """The NFC endpoint answering 500 half way through is the ordinary way an export dies:
    a host that went into maintenance, a network that dropped. The lease has to go back."""
    lease = FakeLease([a_disk()])
    entity = a_vm()
    entity.ExportVm = lambda: lease

    def explode(*_a, **_kw):
        raise TaskFailed("export of x.vmdk was refused", detail="HTTP 500 internal error")

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", explode)

    with pytest.raises(TaskFailed) as caught:
        vapps.export(a_session(), entity, tmp_path / "x.ova")

    assert "HTTP 500" in (caught.value.detail or "")
    assert lease.aborted, "a lease left open holds the machine until vCenter times it out"
    assert not lease.completed


def test_two_disks_that_number_the_same_get_unique_filenames(monkeypatch, tmp_path):
    """A vApp leases every member's disks at once and vCenter numbers them per VM, so two
    members each offer a `disk-0`. Named the same they are the same temp path — one
    download's cleanup deletes the file another is still packing, and the OVA loses a disk.
    The plan makes each name unique, so `_fetch` is asked for two distinct files."""
    lease = FakeLease([a_disk(key="/vm-1/scsi0:0", url="https://esxi/nfc/a/disk-0.vmdk"),
                       a_disk(key="/vm-2/scsi0:0", url="https://esxi/nfc/b/disk-0.vmdk")])
    entity = a_vm()
    entity.ExportVm = lambda: lease
    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)

    names: list[str] = []
    monkeypatch.setattr(vapps, "_fetch",
                        lambda _session, _url, filename, *a, **k: names.append(filename)
                        or (0, ""))
    vapps.export(a_session(), entity, tmp_path / "x.ova")

    assert len(names) == 2, names
    assert len(set(names)) == 2, f"the two disks collided on one filename: {names}"


def test_a_descriptor_vcenter_will_not_write_is_reported_and_the_lease_released(
        monkeypatch, tmp_path):
    """`CreateDescriptor` returning errors is the last thing that can go wrong before the
    archive is closed, and it is the one that produced an unimportable OVA for a release:
    the error list was there to be read and nothing read it."""
    lease = FakeLease([a_disk()])
    entity = a_vm()
    entity.ExportVm = lambda: lease

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", lambda *_a, **_kw: (1024, "digest"))
    session = a_session(errors=[SimpleNamespace(msg="Unsupported hardware version")])

    with pytest.raises(TaskFailed) as caught:
        vapps.export(session, entity, tmp_path / "x.ova")

    assert "Unsupported hardware version" in (caught.value.detail or "")
    assert lease.aborted


def test_a_failed_export_does_not_leave_a_finished_looking_archive(monkeypatch, tmp_path):
    """The tar is opened before the first disk is read, so a failure half way through used
    to leave `x.ova` on disk: the right name, the right suffix, and a truncated archive
    inside. `template add` on one says *this archive contains no .ovf descriptor*, which
    sends somebody looking at the wrong thing entirely."""
    lease = FakeLease([a_disk()])
    entity = a_vm()
    entity.ExportVm = lambda: lease

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", lambda *_a, **_kw: (_ for _ in ()).throw(
        TaskFailed("export of disk-0.vmdk was refused", detail="HTTP 503")))

    archive = tmp_path / "half.ova"
    with pytest.raises(TaskFailed):
        vapps.export(a_session(), entity, archive)

    assert not archive.exists(), "a partial OVA under a finished name is a trap"


def test_a_finished_export_is_a_readable_archive(monkeypatch, tmp_path):
    """The other side of the line above: when nothing fails, the file is there, it opens,
    and the lease was completed rather than aborted."""
    lease = FakeLease([a_disk()])
    entity = a_vm()
    entity.ExportVm = lambda: lease

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", lambda *_a, **_kw: (1024, "digest"))

    archive = tmp_path / "whole.ova"
    result = vapps.export(a_session(), entity, archive)

    assert archive.exists() and tarfile.is_tarfile(archive)
    assert lease.completed and not lease.aborted
    # The whole export in one line: how long it took, so the CLI can print an average.
    assert "seconds" in result and result["seconds"] >= 0


def test_a_finished_file_reads_100_and_the_global_bar_weights_by_file():
    """The percentages the bars draw, decided in the model rather than the renderer: a
    finished file is 100 whether or not its size was known; one still streaming with no
    size has no percentage (its bar pulses); and the global bar is the mean of the files,
    so it climbs as disks finish and reaches 100 only when the last does."""
    prog = vapps.ExportProgress(file_count=2)

    a = prog.start_file("disk-0.vmdk", 0)   # no declared size
    b = prog.start_file("disk-1.vmdk", 1000)
    prog.advance(a, 5_000)
    prog.advance(b, 500)

    # A streaming file with no size has no percentage; one with a size has a real one.
    assert a.percent == 0.0 and a.known is False, "an unknown-size stream is not a false 0"
    assert b.percent == 50.0 and b.known is True
    # Global is the file-weighted mean: (0 + 0.5) / 2 = 25%.
    assert prog.percent == 25.0

    prog.finish_file(a)
    assert a.percent == 100.0 and a.known is True, "a finished file is 100 without a size"
    # (1.0 + 0.5) / 2 = 75%.
    assert prog.percent == 75.0

    prog.finish_file(b)
    assert prog.percent == 100.0, "every file done is a full global bar"


def test_the_progress_bar_finishes_at_100_even_with_no_declared_size(monkeypatch, tmp_path):
    """A disk the host streams with no Content-Length has no byte denominator, so a
    byte-based bar sat at 0 the whole export and a finished one showed 0% — the bug the
    multi-disk export surfaced. The global bar is weighted by files instead, and a file is
    100 once done whether or not its size was ever known, so a finished export reads 100."""
    lease = FakeLease([a_disk()])
    entity = a_vm()
    entity.ExportVm = lambda: lease

    def fetch(session, url, filename, destination, tar, progress, on_progress,
              *, tar_lock=None, cancel=None):
        # The real _fetch lifecycle, minus the wire: start with no declared size (0),
        # stream some bytes, finish. A finished file with total 0 must still read 100.
        fp = progress.start_file(filename, 0)
        progress.advance(fp, 1024)
        if on_progress:
            on_progress(progress)
        progress.finish_file(fp)
        return 1024, "digest"

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", fetch)

    seen: list[float] = []
    vapps.export(a_session(), entity, tmp_path / "whole.ova",
                 on_progress=lambda p: seen.append(p.percent))

    assert seen, "the bar was never updated"
    # Mid-stream it was not a false 100 (the old byte-based bug in reverse), and the end is.
    assert seen[0] < 100.0, "the bar jumped to 100 before the only file finished"
    assert seen[-1] == 100.0, f"the bar stopped at {seen[-1]:.0f}% on a finished export"


def test_the_export_ticks_the_lease_on_a_thread_not_per_chunk(monkeypatch, tmp_path):
    """The importer's keepalive, pointed the other way: a daemon thread ticks the lease
    regardless of what the transfer is doing — a stall, or the minutes tar spends copying
    a large disk into the archive — where the old per-chunk tick went silent exactly when
    the transfer did, and vCenter drops an idle lease at 300s. `_fetch` no longer touches
    the lease at all."""
    import inspect

    # The signature dropped its `lease` argument — the loop spends its time on bytes, not
    # on a SOAP round trip per megabyte.
    assert "lease" not in inspect.signature(vapps._fetch).parameters

    lease = FakeLease([a_disk()])
    entity = a_vm()
    entity.ExportVm = lambda: lease
    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)

    started: list[bool] = []
    monkeypatch.setattr(vapps._Keepalive, "start",
                        lambda self: started.append(True))
    monkeypatch.setattr(vapps._Keepalive, "stop", lambda self: None)
    monkeypatch.setattr(vapps, "_fetch", lambda *_a, **_kw: (1024, "digest"))

    vapps.export(a_session(), entity, tmp_path / "whole.ova")
    assert started, "the export never started its keepalive thread"


def test_a_disk_that_dies_mid_stream_leaves_no_temp_beside_the_archive(monkeypatch, tmp_path):
    """The OVA form streams each disk to a temp file beside the archive and copies it in;
    a stream that dies half way used to leave that partial temp behind. The archive is
    already deleted on failure — the temp beside it should go too, or a retry finds a
    stale file under the disk's name."""
    import httpx

    from zcli_vsphere import vapps

    class _DyingStream:
        status_code = 200
        headers = {"content-length": "8192"}

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def iter_bytes(self, _n):
            yield b"x" * 4096
            raise httpx.ReadError("connection dropped mid-disk")

    class _Client:
        def __init__(self, *_a, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def stream(self, *_a, **_kw):
            return _DyingStream()

    monkeypatch.setattr(httpx, "Client", _Client)
    session = SimpleNamespace(
        si=SimpleNamespace(_stub=SimpleNamespace(cookie="c")),
        env=SimpleNamespace(host="vcsa"))

    with tarfile.open(tmp_path / "x.ova", "w") as tar, pytest.raises(httpx.ReadError):
        vapps._fetch(session, "https://esxi/nfc/x/disk-0.vmdk", "x-disk-0.vmdk",
                     tmp_path, tar, vapps.ExportProgress(), None)

    assert not (tmp_path / "x-disk-0.vmdk").exists(), (
        "a partial temp disk was left beside the archive after the stream died")


def test_several_disks_transfer_at_once_and_the_archive_is_deterministic(monkeypatch, tmp_path):
    """`--max-concurrent` overlaps the disks the way the vSphere Client does, and the
    archive it produces reads the same however the race finished: the descriptor and the
    manifest list files in the lease's order, not the order they completed."""
    import threading

    disks = [a_disk(key=f"/vm-1/scsi0:{i}", url=f"https://esxi/nfc/x/disk-{i}.vmdk")
             for i in range(4)]
    for i, d in enumerate(disks):
        d.targetId = f"disk-{i}.vmdk"
    lease = FakeLease(disks)
    entity = a_vm()
    entity.ExportVm = lambda: lease

    live = 0
    peak = 0
    gate = threading.Lock()

    def fetch(session, url, filename, destination, tar, progress, on_progress,
              *, tar_lock=None, cancel=None):
        nonlocal live, peak
        with gate:
            live += 1
            peak = max(peak, live)
        time.sleep(0.02)  # long enough that serial would never overlap
        with gate:
            live -= 1
        fp = progress.start_file(filename, 1024)
        progress.advance(fp, 1024)
        return 1024, f"d-{filename}"

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", fetch)

    seen_planned: list[list[str]] = []
    result = vapps.export(a_session(), entity, tmp_path / "multi.ova", max_concurrent=4,
                          on_progress=lambda p: seen_planned.append(list(p.planned)))
    assert peak > 1, f"the disks did not overlap — peak in flight was {peak}"

    # The rows draw in the lease's disk order, not the order the transfers raced — so the
    # planned list the child bars are built from is disk-0, disk-1, disk-2, disk-3.
    assert seen_planned and seen_planned[-1] == [
        "multi-disk-0.vmdk", "multi-disk-1.vmdk", "multi-disk-2.vmdk", "multi-disk-3.vmdk"]

    # Deterministic order: the four disks in the lease's order, whatever finished first.
    def suffixes(res, stem):
        return [f["name"][len(stem):] for f in res["files"]]

    order = suffixes(result, "multi")
    assert order == [".ovf", "-disk-0.vmdk", "-disk-1.vmdk", "-disk-2.vmdk",
                     "-disk-3.vmdk", ".mf"], order

    # And one concurrency is honoured as plain serial — no overlap, same order out.
    peak = 0
    result1 = vapps.export(a_session(), entity, tmp_path / "serial.ova", max_concurrent=1)
    assert peak == 1, f"max_concurrent=1 still overlapped: {peak}"
    assert suffixes(result1, "serial") == order


def test_an_aborted_export_removes_every_file_it_wrote(tmp_path):
    """A Ctrl+C must leave nothing useless on disk: not the truncated archive, not the
    per-disk temp files beside it (which an abandoned worker leaves), and not an OVF
    directory this run created — but never a file or a directory that was there first."""
    # ── OVA: the archive and the per-disk temps beside it ────────────────────
    (tmp_path / "x-disk-0.vmdk").write_bytes(b"partial")
    (tmp_path / "x-disk-1.vmdk").write_bytes(b"partial")
    archive = tmp_path / "x.ova"
    archive.write_bytes(b"truncated tar")
    plan = [(SimpleNamespace(), "x-disk-0.vmdk"), (SimpleNamespace(), "x-disk-1.vmdk")]

    vapps._remove_partial(archive, "x", plan, as_ova=True, existed=False)
    assert not archive.exists()
    assert not (tmp_path / "x-disk-0.vmdk").exists()
    assert not (tmp_path / "x-disk-1.vmdk").exists()

    # ── OVF directory: the descriptor, the manifest, the disks, and the dir ──
    outdir = tmp_path / "out"
    outdir.mkdir()
    (outdir / "out-disk-0.vmdk").write_bytes(b"d")
    (outdir / "out.ovf").write_bytes(b"o")
    (outdir / "out.mf").write_bytes(b"m")

    vapps._remove_partial(outdir, "out", [(SimpleNamespace(), "out-disk-0.vmdk")],
                          as_ova=False, existed=False)
    assert not outdir.exists(), "the directory this run created is removed too"

    # ── a pre-existing target is left alone ──────────────────────────────────
    kept = tmp_path / "keep.ova"
    kept.write_bytes(b"someone else's archive")
    vapps._remove_partial(kept, "keep", [], as_ova=True, existed=True)
    assert kept.exists(), "a pre-existing archive must not be deleted"


def test_a_failing_disk_tears_the_export_down_without_waiting_on_the_others(monkeypatch, tmp_path):
    """A Ctrl+C, or one disk refusing, must not leave the command hung while the other
    workers finish reads that will not return — the shape that let a second Ctrl+C escape
    as a KeyboardInterrupt out of the interpreter's thread shutdown. The lease is aborted
    (which drops the connections) and the pool torn down without waiting, and the cancel
    flag stops the still-streaming workers promptly, so the whole thing unwinds fast."""
    import threading
    import time as _time

    disks = [a_disk(key=f"/vm-1/scsi0:{i}", url=f"https://esxi/nfc/x/disk-{i}.vmdk")
             for i in range(4)]
    for i, d in enumerate(disks):
        d.targetId = f"disk-{i}.vmdk"
    lease = FakeLease(disks)
    entity = a_vm()
    entity.ExportVm = lambda: lease

    def fetch(session, url, filename, destination, tar, progress, on_progress,
              *, tar_lock=None, cancel=None):
        if "disk-0" in filename:
            raise TaskFailed("disk-0 refused", detail="HTTP 500")
        # The others stream until told to stop — the chunk loop's cancel check, sped up.
        fp = progress.start_file(filename, 0)
        for _ in range(2000):
            if cancel is not None and cancel.is_set():
                raise Aborted("export cancelled")
            progress.advance(fp, 1)
            _time.sleep(0.005)
        return 2000, "digest"

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", fetch)

    start = _time.monotonic()
    with pytest.raises(TaskFailed):
        vapps.export(a_session(), entity, tmp_path / "x.ova", max_concurrent=4)
    elapsed = _time.monotonic() - start

    assert lease.aborted, "the lease was not aborted when a disk failed"
    assert elapsed < 3.0, (
        f"the export waited on the other workers ({elapsed:.1f}s) instead of tearing down")
    # No worker thread is left running, so the interpreter's shutdown has nothing to hang on.
    export_threads = [t for t in threading.enumerate() if "ThreadPoolExecutor" in t.name]
    for _ in range(200):
        if not any(t.is_alive() for t in export_threads):
            break
        _time.sleep(0.01)
    assert not any(t.is_alive() for t in export_threads), "a worker outlived the teardown"


def test_export_options_reach_the_descriptor_and_default_to_none(monkeypatch, tmp_path):
    """vCenter's three advanced checkboxes are off by default, and so is this: an export
    with no `include` passes `exportOption=[]`, and one that asks passes the API names."""
    lease = FakeLease([a_disk()])
    entity = a_vm()
    entity.ExportVm = lambda: lease
    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", lambda *_a, **_kw: (1024, "digest"))

    seen: list[list[str]] = []

    def create_descriptor(obj, cdp):
        seen.append(list(cdp.exportOption or []))
        return SimpleNamespace(error=None, ovfDescriptor="<Envelope/>")

    session = SimpleNamespace(content=SimpleNamespace(
        ovfManager=SimpleNamespace(CreateDescriptor=create_descriptor)))

    vapps.export(session, entity, tmp_path / "plain.ova")
    assert seen[-1] == [], "the default export must not opt into any advanced option"

    vapps.export(session, entity, tmp_path / "ids.ova", include=("uuid", "mac"))
    assert seen[-1] == ["uuid", "mac"], "the asked-for options must reach the descriptor"


# ── import ───────────────────────────────────────────────────────────────────


def a_plan(tmp_path, *, method="cache", name="tpl"):
    ova = tmp_path / f"{name}.ova"
    if not ova.exists():
        with tarfile.open(ova, "w") as tar:
            payload = tmp_path / f"{name}.vmdk"
            payload.write_bytes(b"x" * 32)
            tar.add(payload, arcname=f"{name}.vmdk")
    template = config.Template(name=name, url=ova.as_uri())
    return SimpleNamespace(
        template=template, method=method, entity_name=name,
        pool=None, folder=None, host=None, datastore=None,
        network_map={}, properties={}, disk_mode="thin", replaces=None,
    )


def test_an_import_spec_vcenter_rejects_costs_nothing(monkeypatch, tmp_path):
    """The order is the point: the spec is validated *before* a lease exists, so a bad OVA
    is a message rather than a half-built VM. This is the call that reported the
    `capacity="0"` every exported OVA carried."""
    plan = a_plan(tmp_path)
    leased = []

    monkeypatch.setattr(importer, "_descriptor_bytes", lambda _t: b"<Envelope/>")
    monkeypatch.setattr(ovf, "parse",
                        lambda _x: SimpleNamespace(single_vm=True, networks=[], properties=[]))
    session = SimpleNamespace(content=SimpleNamespace(ovfManager=SimpleNamespace(
        CreateImportSpec=lambda **_kw: SimpleNamespace(
            error=[SimpleNamespace(msg="Line 9: Invalid value '0' for attribute 'capacity'")],
            warning=[], importSpec=None, fileItem=[]))))
    plan.pool = SimpleNamespace(ImportVApp=lambda **_kw: leased.append(1))

    with pytest.raises(TaskFailed) as caught:
        importer.import_ova(session, plan)

    assert "Invalid value '0'" in (caught.value.detail or "")
    assert not leased, "the spec is checked before a lease is taken, so a bad OVA is free"


def test_an_upload_the_host_rejects_aborts_the_lease(monkeypatch, tmp_path):
    """A 405 on the PUT is not hypothetical — it is what the host answered when a file was
    POSTed that it only takes by PUT, and the import sat there holding a lease. What must
    happen is the abort: vCenter keeps the half-built VM until it is told."""
    plan = a_plan(tmp_path)
    file_item = SimpleNamespace(deviceId="k", path=f"{plan.template.name}.vmdk",
                                size=32, create=True)
    lease = FakeLease([SimpleNamespace(importKey="k", url="https://esxi/nfc/x/disk-0.vmdk")])

    monkeypatch.setattr(importer, "_descriptor_bytes", lambda _t: b"<Envelope/>")
    monkeypatch.setattr(ovf, "parse",
                        lambda _x: SimpleNamespace(single_vm=True, networks=[], properties=[]))
    monkeypatch.setattr(importer, "_await_lease", lambda *_a, **_kw: None)

    class _Client:
        def __init__(self, *_a, **_kw): pass
        def __enter__(self): return self
        def __exit__(self, *_exc): return False
        def request(self, _verb, _url, content, headers):
            b"".join(content)
            return SimpleNamespace(status_code=405, reason_phrase="Method Not Allowed",
                                   text="Cannot POST to non-disk files")

    monkeypatch.setattr(httpx, "Client", _Client)
    session = SimpleNamespace(
        env=SimpleNamespace(host="vcsa"), si=SimpleNamespace(_stub=SimpleNamespace(cookie="c")),
        content=SimpleNamespace(ovfManager=SimpleNamespace(
            CreateImportSpec=lambda **_kw: SimpleNamespace(
                error=[], warning=[], importSpec=object(), fileItem=[file_item]))))
    plan.pool = SimpleNamespace(ImportVApp=lambda **_kw: lease)

    with pytest.raises(TaskFailed) as caught:
        importer.import_ova(session, plan)

    assert "405" in (caught.value.detail or "") and "Cannot POST" in (caught.value.detail or "")
    assert lease.aborted, "the lease must go back, or vCenter keeps the partial VM"
    assert not lease.completed


def test_a_source_that_goes_quiet_falls_back_to_the_cache(monkeypatch, tmp_path):
    """`--method auto` exists for a source that stalls — a web server that stops sending
    half way through a gigabyte. The fallback stages the file locally and sends it again;
    what proves it is that the download happened and the upload was retried, not that a
    message said so."""
    plan = a_plan(tmp_path, method="auto")
    file_item = SimpleNamespace(deviceId="k", path=f"{plan.template.name}.vmdk",
                                size=32, create=False)
    lease = FakeLease([SimpleNamespace(importKey="k", url="https://esxi/nfc/x/disk-0.vmdk")])
    staged = []
    attempts = []

    def put(session, plan_, lease_, url, item, progress, on_progress, method):
        attempts.append(method)
        if len(attempts) == 1:
            raise importer._Stalled(item.path)

    monkeypatch.setattr(importer, "_put", put)
    monkeypatch.setattr(importer, "download", lambda template, **_kw: staged.append(template))

    importer._upload(SimpleNamespace(env=SimpleNamespace(host="vcsa")), plan, lease,
                     SimpleNamespace(fileItem=[file_item]), importer.Progress(), None)

    assert attempts == ["cache", "cache"], attempts
    assert staged, "the fallback has to stage the file before sending it again"


def test_a_stall_is_raised_when_the_method_was_chosen_by_hand(monkeypatch, tmp_path):
    """`--method stream` is an instruction, not a preference: falling back to a gigabyte of
    disk behind somebody's back is not a favour."""
    plan = a_plan(tmp_path, method="stream")
    file_item = SimpleNamespace(deviceId="k", path=f"{plan.template.name}.vmdk",
                                size=32, create=False)
    lease = FakeLease([SimpleNamespace(importKey="k", url="https://esxi/nfc/x/disk-0.vmdk")])
    staged = []

    def put(*_a, **_kw):
        raise importer._Stalled("disk-0.vmdk")

    monkeypatch.setattr(importer, "_put", put)
    monkeypatch.setattr(importer, "download", lambda template, **_kw: staged.append(template))

    with pytest.raises(importer._Stalled):
        importer._upload(SimpleNamespace(env=SimpleNamespace(host="vcsa")), plan, lease,
                         SimpleNamespace(fileItem=[file_item]), importer.Progress(), None)

    assert not staged, "a named method is not overridden by a stall"


def test_the_keepalive_stops_when_the_transfer_does(monkeypatch):
    """A lease is dropped by vCenter if nothing reports progress, so a thread ticks while a
    multi-gigabyte PUT runs. It is a daemon and it has to stop on the way out — a thread
    still poking an aborted lease logs an error a minute after the command exited."""
    lease = FakeLease()
    progress = importer.Progress()
    with importer._Keepalive(lease, progress) as alive:
        assert alive._thread.is_alive()
    assert not alive._thread.is_alive(), "the keepalive outlived the transfer"


def test_an_abort_never_masks_the_failure_that_caused_it(monkeypatch):
    """The abort is best-effort on purpose: a lease that has already gone away raises, and
    that exception must not replace the one being reported. This is why `_abort` swallows —
    and the swallow is worth a test, because it is the kind of thing a tidy-up refactor
    removes."""
    class Gone:
        state = vim.HttpNfcLease.State.ready

        def HttpNfcLeaseAbort(self):    # noqa: N802
            raise vim.fault.NotFound(msg="the lease no longer exists")

    importer._abort(Gone())     # must not raise
    vapps._abort(Gone())


def test_a_local_ova_is_read_from_disk_and_never_from_the_network(monkeypatch, tmp_path):
    """The fault that made a `file://` template unsyncable was not a fault of the network —
    it was the transfer method being overwritten, so the reader went to httpx with a path.
    Locked here as well as at the unit level: reading a local archive must not construct an
    HTTP client at all."""
    plan = a_plan(tmp_path, name="local")

    def refuse(*_a, **_kw):
        raise AssertionError("a local OVA must not be read over HTTP")

    monkeypatch.setattr(httpx, "Client", refuse)
    chunks = b"".join(importer._member_stream(plan.template, "local.vmdk", "cache"))
    assert chunks == b"x" * 32
    assert Path(importer.cache_path(plan.template)).exists()
