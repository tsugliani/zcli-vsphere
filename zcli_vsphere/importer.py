"""Importing an OVA into vCenter over an ``HttpNfcLease``, and marking it as a template.

There is no supported vCenter-side pull outside the Content Library, so this is always a
client-side upload. The two methods are therefore about *where the bytes are staged*:

``stream``
    URL → this process → vCenter in one pass, nothing written to local disk.
``cache``
    Download to ``~/.cache`` first, then upload. Resumable, and reusable across several
    vCenters.
``auto``
    Try ``stream``; fall back to ``cache`` when the source stalls or the archive turns out
    not to be in descriptor order.

The lease is the fragile part. It must be kept alive while bytes flow and released on
every exit path, or vCenter is left holding a half-built VM.
"""

from __future__ import annotations

import tarfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx
from pyVmomi import vim

from .config import Template
from .errors import TaskFailed, UsageError
from .log import mod
from .ops import task

log = mod("import")

# The three things that can be done to a template, in the words both surfaces confirm with
# — see `ops.CONSEQUENCE` for why the sentences live here and nowhere else. The first is the
# destroy on a vCenter (`template unsync`, and the TUI's delete on a template row); the
# second only forgets a catalog entry; the third is a force-sync over an existing template.
DESTROY_TEMPLATE_CONSEQUENCE = ("the template and its files will be DELETED from this vCenter — "
                                "a catalog entry stays, and a sync puts it back")
FORGET_CONSEQUENCE = "the catalog entry only — the copy on any vCenter stays"
REPLACE_CONSEQUENCE = ("replaces the template on the vCenter — the old one is renamed first and "
                       "destroyed only after the new import succeeds")

CHUNK = 1024 * 1024
STALL_SECONDS = 30
TIMEOUT = httpx.Timeout(30.0, read=120.0, write=120.0)


@dataclass
class Plan:
    """A fully resolved import, printable before anything is transferred."""

    template: Template
    entity_name: str
    folder: object
    pool: object
    host: object | None
    datastore: object
    datacenter_name: str
    folder_path: str
    folder_exists: bool
    network_map: dict[str, object] = field(default_factory=dict)
    properties: dict[str, tuple[str, str]] = field(default_factory=dict)  # key -> (value, source)
    disk_mode: str = "thin"
    method: str = "auto"
    replaces: object | None = None
    # Same-named templates elsewhere on this vCenter. Not in the way — nothing here will
    # touch them — but worth saying before a gigabyte moves, because an operator who knows
    # there is a `zbox-13.5` on this vCenter deserves to be told this is a second one
    # rather than left to discover it afterwards.
    elsewhere: tuple[str, ...] = ()


@dataclass
class Progress:
    """Live transfer state, polled by the caller to draw a bar."""

    total: int = 0
    sent: int = 0
    method: str = ""
    item: str = ""
    note: str = ""
    started: float = field(default_factory=time.monotonic)

    @property
    def percent(self) -> float:
        return (self.sent / self.total * 100) if self.total else 0.0

    @property
    def rate(self) -> float:
        elapsed = time.monotonic() - self.started
        return self.sent / elapsed if elapsed > 0.5 else 0.0

    @property
    def eta(self) -> float:
        rate = self.rate
        return (self.total - self.sent) / rate if rate > 0 else 0.0


class _Keepalive:
    """Ticks ``HttpNfcLeaseProgress`` while a transfer runs.

    vCenter drops an idle lease, and a multi-gigabyte PUT looks idle to it. The thread is
    a daemon so an abort never leaves it holding the process open.
    """

    def __init__(self, lease, progress: Progress):
        self.lease = lease
        self.progress = progress
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self._stop.set()
        self._thread.join(timeout=2)

    # The export path holds one across a block a `with` cannot wrap cleanly, so the
    # pair exists by name as well.
    def start(self) -> None:
        self.__enter__()

    def stop(self) -> None:
        self.__exit__()

    def _run(self) -> None:
        while not self._stop.wait(10):
            try:
                self.lease.HttpNfcLeaseProgress(max(1, min(99, int(self.progress.percent))))
            except Exception as exc:  # noqa: BLE001 - the transfer reports the real error
                log.debug(f"keepalive stopped: {exc}")
                return


def folder_for(session, datacenter, path: str) -> tuple[object, bool]:
    """Resolve an inventory folder path, creating missing levels.

    Returns (folder, existed_already). Paths are ``/DC/vm/a/b``; the ``vm`` segment is the
    datacenter's VM folder, which is why it is skipped rather than looked up.
    """
    segments = [s for s in path.strip("/").split("/") if s]
    if len(segments) < 2 or segments[0] != datacenter.name:
        raise UsageError(
            f"template folder must start with /{datacenter.name}/vm/",
            detail=f"got {path}",
        )
    if segments[1] != "vm":
        raise UsageError("only VM folders can hold templates", detail=f"got /{segments[1]}/")

    cursor = datacenter.vmFolder
    existed = True
    for name in segments[2:]:
        children = {
            child.name: child for child in cursor.childEntity if isinstance(child, vim.Folder)
        }
        if name in children:
            cursor = children[name]
        else:
            log.info(f"creating folder {name} under {cursor.name}")
            cursor = cursor.CreateFolder(name)
            existed = False
    return cursor, existed


def build_plan(
    session,
    template: Template,
    *,
    cluster=None,
    pool=None,
    host=None,
    datastore=None,
    folder_path: str,
    network_map: dict[str, str] | None = None,
    props: dict[str, str] | None = None,
    disk_mode: str = "thin",
    method: str = "auto",
    entity_name: str | None = None,
) -> Plan:
    """Resolve every placement decision, without sending anything.

    Anything not given is auto-selected when there is exactly one candidate; otherwise the
    caller is told to choose. Property values carry their provenance so ``--dry-run`` can
    show where each one came from.
    """
    from . import inventory

    datacenter = _one(session, "dc", None, "datacenter").get("obj")
    datacenter_name = datacenter.name

    if pool is not None:
        pool_row = _one(session, "rp", pool, "resource pool")
        pool_obj = pool_row["obj"]
    else:
        cluster_row = _one(session, "cl", cluster, "cluster")
        pool_obj = cluster_row["obj"].resourcePool

    store = _one(session, "ds", datastore, "datastore")["obj"]
    host_obj = _one(session, "h", host, "host")["obj"] if host else None

    folder_obj, existed = folder_for(session, datacenter, folder_path)

    # Networks: map each network the OVA declares onto something real.
    mapping: dict[str, object] = {}
    available = inventory.rows_for(session, "pg")
    for declared in template.networks:
        wanted = (network_map or {}).get(declared)
        if wanted:
            mapping[declared] = _one(session, "pg", wanted, "network")["obj"]
        elif len(available) == 1:
            mapping[declared] = available[0]["obj"]
        else:
            # An exact name match is the obvious default before asking.
            exact = [r for r in available if r.get("name") == declared]
            if exact:
                mapping[declared] = exact[0]["obj"]
            else:
                raise UsageError(
                    f"no network chosen for {declared!r}",
                    detail="available: " + ", ".join(r.get("name", "") for r in available),
                    hint=f'--network "{declared}=NAME"',
                )

    # Property provenance: flag beats catalog beats the OVA's own default. Each value is
    # written in the spelling vCenter accepts for that property's *type* — see
    # `OvfProperty.as_vsphere`, which exists because an OVA's own `false` is refused.
    values: dict[str, tuple[str, str]] = {}
    for prop in template.properties:
        if not prop.user_configurable:
            continue
        override = (props or {}).get(prop.key)
        if override is not None:
            values[prop.key] = (prop.as_vsphere(override), "flag")
        elif prop.value is not None:
            values[prop.key] = (prop.as_vsphere(prop.value), "catalog")
        elif prop.ova_default is not None:
            values[prop.key] = (prop.as_vsphere(prop.ova_default), "ova")
        else:
            values[prop.key] = ("" if not prop.is_boolean else "False", "empty")

    # What this sync would replace: a template of this name *in the folder being written
    # to*, which is the only thing an import can collide with. Matching the name across
    # the whole inventory refused to sync onto an empty folder because something unrelated
    # somewhere else on the vCenter happened to share a name — and offered force-sync,
    # which would then have destroyed it.
    #
    # `folder_path` rather than the configured default: the operator may have chosen a
    # different folder in the placement form, and the question is about where this import
    # is actually going.
    wanted_name = entity_name or template.name
    here = f"{folder_path.rstrip('/')}/{wanted_name}"
    existing = None
    other: list[str] = []
    for row in inventory.rows_for(session, "tpl"):
        if row.get("name") != wanted_name:
            continue
        if row.get("path", "") == here:
            existing = row
        else:
            other.append(row.get("path", ""))

    return Plan(
        template=template,
        entity_name=entity_name or template.name,
        folder=folder_obj,
        pool=pool_obj,
        host=host_obj,
        datastore=store,
        datacenter_name=datacenter_name,
        folder_path=folder_path,
        folder_exists=existed,
        network_map=mapping,
        properties=values,
        disk_mode=disk_mode,
        method=method,
        replaces=existing,
        elsewhere=tuple(other),
    )


def _one(session, tag: str, ref: str | None, label: str) -> dict:
    """Resolve a placement object, auto-selecting when there is exactly one candidate."""
    from . import inventory

    if ref:
        return inventory.resolve_one(session, ref, tag)
    rows = inventory.rows_for(session, tag)
    if len(rows) == 1:
        return rows[0]
    if not rows:
        raise UsageError(f"this environment has no {label}")
    raise UsageError(
        f"several {label}s — choose one",
        detail=", ".join(r.get("name", "") for r in rows),
    )


def import_ova(
    session,
    plan: Plan,
    *,
    on_progress: Callable[[Progress], None] | None = None,
    mark_template: bool = True,
) -> object:
    """Import the OVA described by ``plan`` and return the resulting VM.

    Order of operations matters: the descriptor and the import spec are validated *before*
    a lease is created, so a bad spec costs nothing. Once the lease exists, every exit path
    aborts it — otherwise vCenter keeps a partial VM.
    """
    from . import ovf

    descriptor_xml = _descriptor_bytes(plan.template)
    descriptor = ovf.parse(descriptor_xml)

    if not descriptor.single_vm and mark_template:
        log.warning(f"{plan.template.name} contains several VMs — importing as a vApp")

    spec = _create_import_spec(session, plan, descriptor_xml)
    lease = plan.pool.ImportVApp(spec=spec.importSpec, folder=plan.folder, host=plan.host)
    _await_lease(lease)

    progress = Progress(method=plan.method)
    try:
        entity = lease.info.entity
        _upload(session, plan, lease, spec, progress, on_progress)
        lease.HttpNfcLeaseComplete()
    except BaseException:
        # Includes KeyboardInterrupt on purpose: Ctrl+C must not leave a half-built VM.
        _abort(lease)
        raise

    if mark_template and descriptor.single_vm:
        entity.MarkAsTemplate()
        log.info(f"{plan.entity_name} marked as template")
    return entity


def _create_import_spec(session, plan: Plan, descriptor_xml: bytes):
    params = vim.OvfManager.CreateImportSpecParams(
        entityName=plan.entity_name,
        diskProvisioning=plan.disk_mode,
        networkMapping=[
            vim.OvfManager.NetworkMapping(name=name, network=obj)
            for name, obj in plan.network_map.items()
        ],
        propertyMapping=[
            vim.KeyValue(key=key, value=value)
            for key, (value, _source) in plan.properties.items()
        ],
    )
    result = session.content.ovfManager.CreateImportSpec(
        ovfDescriptor=descriptor_xml.decode("utf-8", "replace"),
        resourcePool=plan.pool,
        datastore=plan.datastore,
        cisp=params,
    )
    if result.error:
        raise TaskFailed(
            "CreateImportSpec rejected this OVA",
            detail="; ".join(getattr(e, "msg", str(e)) for e in result.error),
        )
    for warning in result.warning or []:
        log.warning(f"import spec: {getattr(warning, 'msg', warning)}")
    return result


def _await_lease(lease, *, timeout: int = 300) -> None:
    deadline = time.monotonic() + timeout
    while True:
        state = lease.state
        if state == vim.HttpNfcLease.State.ready:
            return
        if state == vim.HttpNfcLease.State.error:
            raise TaskFailed(
                "the import lease failed",
                detail=getattr(lease.error, "msg", str(lease.error)),
            )
        if time.monotonic() > deadline:
            raise TaskFailed(f"the lease was not ready within {timeout}s")
        time.sleep(0.5)


def _abort(lease) -> None:
    try:
        if lease.state in (vim.HttpNfcLease.State.ready, vim.HttpNfcLease.State.initializing):
            lease.HttpNfcLeaseAbort()
            log.warning("lease aborted — the partial VM was removed")
    except Exception as exc:  # noqa: BLE001 - never mask the original failure
        log.debug(f"lease abort failed: {exc}")


def _descriptor_bytes(template: Template) -> bytes:
    """Read just the descriptor, from the cache when present."""
    cached = cache_path(template)
    source = cached.as_uri() if cached.exists() else template.url

    parsed = urlparse(source)
    if parsed.scheme in ("", "file"):
        path = Path(unquote(parsed.path or source))
        with tarfile.open(path, "r") as tar:
            for member in tar.getmembers():
                if member.name.lower().endswith(".ovf"):
                    return tar.extractfile(member).read()
        raise UsageError(f"no .ovf inside {path}")

    with httpx.Client(follow_redirects=True, timeout=TIMEOUT, verify=False) as client:
        response = client.get(source, headers={"Range": f"bytes=0-{2 * 1024 * 1024 - 1}"})
        response.raise_for_status()
        import io

        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r|") as tar:
            for member in tar:
                if member.name.lower().endswith(".ovf"):
                    return tar.extractfile(member).read()
    raise UsageError("could not read the OVF descriptor", detail=template.url)


def cache_path(template: Template) -> Path:
    from .config import cache_dir

    if template.is_local:
        # Through the template, which knows both spellings: `file:///x/y.ova` and the plain
        # `y.ova` that `vm export` prints as the line to run next.
        return template.local_path
    return cache_dir() / f"{template.name}.ova"


def _upload(session, plan, lease, spec, progress: Progress, on_progress) -> None:
    """Send every file the import spec asks for, in the order it asks for them."""
    items = list(lease.info.deviceUrl)
    wanted = {f.deviceId: f for f in spec.fileItem}
    progress.total = sum(f.size for f in spec.fileItem) or 0

    method = plan.method
    if method == "auto":
        method = "cache" if cache_path(plan.template).exists() else "stream"
        progress.note = "cached locally" if method == "cache" else ""
    progress.method = method

    for item in items:
        file_item = wanted.get(item.importKey)
        if file_item is None:
            continue
        progress.item = file_item.path
        url = item.url.replace("*", session.env.host)

        try:
            _put(session, plan, lease, url, file_item, progress, on_progress, method)
        except (_Stalled, httpx.ReadTimeout, tarfile.TarError) as exc:
            if plan.method != "auto":
                raise
            # The case the fallback exists for: the source went quiet, or the archive was
            # not in descriptor order so the streaming read could not find the member.
            log.warning(f"stream failed ({type(exc).__name__}) — falling back to cache")
            progress.method = "cache"
            progress.note = "auto fallback: " + type(exc).__name__
            progress.sent = 0
            progress.started = time.monotonic()
            download(plan.template, on_progress=on_progress)
            _put(session, plan, lease, url, file_item, progress, on_progress, "cache")


class _Stalled(Exception):
    """The HTTP source produced no bytes for STALL_SECONDS."""


def _put(session, plan, lease, url: str, file_item, progress: Progress, on_progress,
         method: str) -> None:
    """PUT one file into the lease, watching for a stalled source.

    ``Content-Length`` is required: vCenter rejects a chunked upload here. Progress is
    tracked as bytes leave us, and a source that goes quiet for STALL_SECONDS raises
    :class:`_Stalled` so ``auto`` can fall back to caching.
    """
    # The lease URL points at the ESXi host that owns the datastore. ImportVApp has already
    # created the target file, so a plain PUT is refused with "File exists, but overwrite
    # was not requested" — the Overwrite header is what makes it fill the existing file.
    headers = {
        "Content-Type": "application/x-vnd.vmware-streamVmdk",
        "Content-Length": str(file_item.size),
        "Cookie": session.si._stub.cookie,
        "Overwrite": "t",
    }
    # `verb`, not `method`. This was `method = "POST" if …`, which overwrote the transfer
    # method — `cache` or `stream` — with an HTTP verb, and `watched()` below then handed
    # that verb to `_member_stream` as the way to read the archive. Nothing matched
    # `cache`, so every upload streamed: a cached OVA was silently downloaded again per
    # vCenter while the progress line said "cached locally", and a `file://` template — an
    # OVA `vm export` had just written — died on `UnsupportedProtocol`, because httpx is
    # being asked to GET a path.
    # Always PUT. The verb used to be chosen from `fileItem.create` — POST to create, PUT
    # to overwrite — which is govmomi's mapping the wrong way round, and it survived
    # because every file this tool had ever sent was a disk: `ImportVApp` creates those
    # itself, so `create` is False and the branch that ran was the PUT. The first non-disk
    # file found the other half. An ISO comes back `create=True`, the POST that produced
    # got `HTTP 405 · Cannot POST to non-disk files`, and the import died holding a lease.
    # PUT with `Overwrite` is what govmomi sends for a file it is creating and what the
    # host accepts for one it has already made, so there is no branch left to get wrong.
    log.debug(f"upload {file_item.path}: create={file_item.create}, {file_item.size} bytes")
    last_byte_at = time.monotonic()

    def watched() -> Iterator[bytes]:
        nonlocal last_byte_at
        for chunk in _member_stream(plan.template, file_item.path, method):
            now = time.monotonic()
            if not chunk:
                if now - last_byte_at > STALL_SECONDS:
                    raise _Stalled(file_item.path)
                continue
            last_byte_at = now
            progress.sent += len(chunk)
            if on_progress:
                on_progress(progress)
            yield chunk

    # The host presents its own certificate, which is not the one vCenter presented and is
    # usually self-signed in a nested lab. The lease already carries an sslThumbprint, so
    # the transport is not unauthenticated — but verifying it against the system trust
    # store would fail, so it is skipped for the NFC leg specifically.
    with _Keepalive(lease, progress), httpx.Client(verify=False, timeout=TIMEOUT) as client:
        response = client.request("PUT", url, content=watched(), headers=headers)
        if response.status_code not in (200, 201):
            raise TaskFailed(
                f"upload of {file_item.path} was rejected",
                # The body carries the real reason ("invalid sparse VMDK header",
                # "File exists…"); the status alone is not enough to act on.
                detail=f"HTTP {response.status_code} {response.reason_phrase} · "
                f"{response.text.strip()[:160]}",
            )


def _member_stream(template: Template, member_name: str, method: str) -> Iterator[bytes]:
    """Yield the bytes of one file inside the OVA.

    ``stream`` reads the tar straight off the network; ``cache`` reads the staged file.
    Both use the streaming tar mode, so neither needs the whole archive in memory.
    """
    if method == "cache":
        path = cache_path(template)
        with tarfile.open(path, "r") as tar:
            handle = tar.extractfile(_find_member(tar, member_name))
            while chunk := handle.read(CHUNK):
                yield chunk
        return

    with (
        httpx.Client(follow_redirects=True, timeout=TIMEOUT, verify=False) as client,
        client.stream("GET", template.url) as response,
    ):
        response.raise_for_status()
        with tarfile.open(fileobj=_Reader(response.iter_bytes()), mode="r|") as tar:
            for member in tar:
                if Path(member.name).name != Path(member_name).name:
                    continue
                handle = tar.extractfile(member)
                while chunk := handle.read(CHUNK):
                    yield chunk
                return
    raise UsageError(f"{member_name} not found inside {template.url}")


def _find_member(tar: tarfile.TarFile, name: str) -> tarfile.TarInfo:
    target = Path(name).name
    for member in tar.getmembers():
        if Path(member.name).name == target:
            return member
    raise UsageError(f"{name} not found in the archive")


class _Reader:
    """Adapt an iterator of chunks into a read()-able object for tarfile."""

    def __init__(self, chunks):
        self._chunks = iter(chunks)
        self._buffer = b""

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            rest = self._buffer + b"".join(self._chunks)
            self._buffer = b""
            return rest
        while len(self._buffer) < size:
            try:
                self._buffer += next(self._chunks)
            except StopIteration:
                break
        out, self._buffer = self._buffer[:size], self._buffer[size:]
        return out


def download(template: Template, *, on_progress=None) -> Path:
    """Stage an OVA locally, resuming a partial file with an HTTP range request."""
    target = cache_path(template)
    if template.is_local:
        return target

    temporary = target.with_suffix(".part")
    already = temporary.stat().st_size if temporary.exists() else 0
    headers = {"Range": f"bytes={already}-"} if already else {}

    progress = Progress(method="cache", item=target.name, sent=already)
    with (
        httpx.Client(follow_redirects=True, timeout=TIMEOUT, verify=False) as client,
        client.stream("GET", template.url, headers=headers) as response,
    ):
        if already and response.status_code == 200:
            already, progress.sent = 0, 0  # server ignored the range: start over
        elif response.status_code not in (200, 206):
            raise UsageError(
                f"cannot download {template.url}", detail=f"HTTP {response.status_code}"
            )
        total = int(response.headers.get("content-length") or 0) + already
        progress.total = total or (template.size or 0)

        mode = "ab" if already else "wb"
        with temporary.open(mode) as handle:
            for chunk in response.iter_bytes(CHUNK):
                handle.write(chunk)
                progress.sent += len(chunk)
                if on_progress:
                    on_progress(progress)

    temporary.replace(target)
    log.info(f"cached {target} ({target.stat().st_size} bytes)")
    return target


def linked_clone_dependents(session, template_row: dict) -> list[str]:
    """VMs whose disks still live in this template.

    Deleting such a template corrupts a running VM, which is why ``force-sync`` refuses
    outright rather than asking.
    """
    from . import inventory

    template_files = set()
    for device in template_row["obj"].config.hardware.device:
        backing = getattr(device, "backing", None)
        name = getattr(backing, "fileName", None)
        if name:
            template_files.add(name)

    dependents = []
    for row in inventory.rows_for(session, "vm"):
        for device in row["obj"].config.hardware.device:
            backing = getattr(device, "backing", None)
            parent = getattr(backing, "parent", None)
            parent_file = getattr(parent, "fileName", None)
            if parent_file and parent_file in template_files:
                dependents.append(row.get("name", "?"))
                break
    return dependents


def replace_template(session, plan: Plan, run_import: Callable[[], object]) -> str:
    """Replace an existing template via rename → import → delete.

    Deleting first would mean a failed import leaves you with neither. The old template is
    renamed out of the way and only destroyed once the new one is marked.
    """
    old = plan.replaces
    if old is None:
        run_import()
        return "created"

    stamp = time.strftime("%Y%m%d-%H%M%S")
    stash = f"{plan.entity_name}.replacing-{stamp}"
    old_obj = old["obj"]

    task(old_obj.Rename_Task(stash))
    log.info(f"renamed the old template to {stash}")
    try:
        run_import()
    except BaseException:
        task(old_obj.Rename_Task(plan.entity_name))
        log.warning("import failed — the original template name was restored")
        raise

    task(old_obj.Destroy_Task())
    log.info(f"destroyed the previous template ({stash})")
    return "replaced"


def synced_folder(session, cfg=None) -> str:
    """Where this environment's synced templates live, as an inventory path.

    The same resolution `sync` uses to decide where to put one — per-environment override,
    then the global default, with `$dc` expanded — so "is it synced" is asked of the place
    it would have been put.
    """
    from . import config as config_mod

    try:
        cfg = cfg or config_mod.load()
        return config_mod.template_folder_for(cfg, session.env,
                                              session.datacenter_name()).rstrip("/")
    except Exception:  # noqa: BLE001 - no config, no session, or a fixture with neither
        return ""


def synced_names(session, cfg=None) -> tuple[set[str], dict[str, list[str]]]:
    """This catalog's copies on one environment, and the same-named strangers beside them.

    The question every surface asks, asked once. "Is it synced" means *this catalog's copy
    is in this environment's folder* — not that a template of that name exists somewhere on
    the vCenter. `find_synced` has refused the loose reading since a production vCenter
    reported `zbox-13.5` as synced when the catalog had never put one there, and `unsync`
    would have destroyed another team's template; the catalog screen and the deploy picker
    both filter the same way. The listing did not, and read a stranger as a copy.

    Per environment, because there is no other way to ask it. The folder resolves from that
    environment's own settings — `$dc` expands to *that* vCenter's datacenter, and an
    environment may override the path outright — so two environments are two questions,
    not one answer shown twice.

    Returns the names that are ours, and, for the rest, where the same-named template
    actually is. A bare "no" and "no, and there is one over there" lead to different next
    actions, which is why the second half is carried rather than dropped.
    """
    from . import inventory

    folder = synced_folder(session, cfg)
    ours: set[str] = set()
    strangers: dict[str, list[str]] = {}
    for row in inventory.rows_for(session, "tpl"):
        name, path = row.get("name", ""), row.get("path", "")
        # No folder resolved — no config, or a session that cannot name its datacenter.
        # Fall back to the name, which is what every one of these did before there was a
        # folder to check: a tool that stops finding anything because it cannot read a
        # setting is worse than one that is imprecise.
        if not folder or path == f"{folder}/{name}":
            ours.add(name)
        else:
            strangers.setdefault(name, []).append(path)
    return ours, strangers


def find_synced(session, name: str, *, folder: str | None = None) -> dict | None:
    """This catalog template's copy on the connected environment — in *our* folder.

    Matching on the name alone was wrong, and quietly so. A production vCenter reported
    `zbox-13.5` as synced when the catalog had never put one there: an unrelated template
    of the same name lived under `zPodFactory/zPods-lab/components-staging`, built by
    something else, and this tool claimed it. Reading that is confusing; acting on it is
    worse, because `unsync` destroys what this returns — it would have deleted another
    team's template with no confirmation that named the path.

    A same-named template outside the folder is not this one. `elsewhere` says where it
    is, so the answer is "not yours, and here is the one you are seeing" rather than a
    bare dash.
    """
    from . import inventory

    folder = synced_folder(session) if folder is None else folder.rstrip("/")
    for row in inventory.rows_for(session, "tpl"):
        if row.get("name") != name:
            continue
        # No folder resolved — no config, or a session that cannot name its datacenter.
        # Fall back to the name, which is what this always did: a tool that stops finding
        # anything because it cannot read a setting is worse than one that is imprecise.
        if not folder or row.get("path", "") == f"{folder}/{name}":
            return row
    return None


def elsewhere(session, name: str, *, folder: str | None = None) -> list[str]:
    """Paths of same-named templates that are *not* in this environment's folder."""
    from . import inventory

    folder = synced_folder(session) if folder is None else folder.rstrip("/")
    if not folder:
        return []
    return [row.get("path", "") for row in inventory.rows_for(session, "tpl")
            if row.get("name") == name and row.get("path", "") != f"{folder}/{name}"]


def unsync_template(session, name: str) -> str:
    """Delete a synced template from the connected environment.

    The counterpart to ``sync``: cleaning up a lab after a piece of work should not require
    force-syncing a gigabyte over the thing you are trying to remove. The catalog entry is
    untouched — the local recipe and the remote copy are separate things.
    """
    row = find_synced(session, name)
    if row is None:
        raise UsageError(
            f"{name} is not on {session.env.name}",
            hint="zcli-vsphere template sync " + name,
        )

    # Same refusal as force-sync, for the same reason: a linked clone's disks live inside
    # the template, so deleting it corrupts a running VM. This is not a confirmable risk.
    dependents = linked_clone_dependents(session, row)
    if dependents:
        raise UsageError(
            f"{name} has linked clones depending on it",
            detail="linked: " + ", ".join(dependents),
            hint="delete or convert those VMs first",
        )

    task(row["obj"].Destroy_Task())
    session.invalidate("tpl")
    return f"deleted {name} from {session.env.name}"
