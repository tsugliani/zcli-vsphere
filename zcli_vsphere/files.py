"""Files on a datastore: what is on it, a directory to put things in, and the upload.

The gap this closes was found by a coverage sweep rather than by a report: `vm hw iso`
mounts an ISO from a datastore, and there was no way to *get* an ISO onto one. The answer
in every other tool is the client's file browser, a wizard and a drag, which is exactly the
kind of thing this tool exists to do in one line.

Three operations, and deliberately only three:

* **list** — what is in a directory, or in a whole tree. Read-only, and the only one that
  needs no confirmation of anything.
* **mkdir** — a place to put things. Idempotent by choice: an operator who runs it twice
  meant it both times, and a refusal there is a stumble rather than a guard.
* **upload** — a local file into that place, streamed, with the progress an ISO deserves.

**There is no delete, and its absence is the feature.** A datastore holds running VMs' disks
next to whatever else is on it, `DeleteDatastoreFile_Task` takes a path and asks nothing,
and a glob in the wrong hands is unrecoverable from this side of the API. Removing a file is
rare, deliberate work; it can be done in the client, where the person doing it has had to
look at the tree first. What this module refuses to do it refuses to do at all rather than
behind a flag, because a flag is a thing scripts learn to pass.

Paths are spelled three ways and this module accepts all three, because the one vSphere
uses is the one nobody can type from memory:

    NFS-05:/ISOS/debian.iso        what this tool prints
    NFS-05/ISOS/debian.iso         what an operator types anyway
    [NFS-05] ISOS/debian.iso       what vCenter calls it, and what `vm hw iso` needs

`DsPath` is the one place that knows the difference, so a command never builds a datastore
path out of string concatenation and `--iso` accepts the friendly spelling too.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from pyVmomi import vim

from .errors import NotFound, TaskFailed, UsageError
from .log import mod

log = mod("files")

# Read in chunks rather than whole: an ISO is gigabytes and the progress bar is the reason
# anybody watches an upload at all.
CHUNK = 1024 * 1024

# `[NFS-05] ISOS/debian.iso` — the vSphere spelling, which is the only ambiguous one: a
# datastore name may contain spaces and a path certainly may.
_BRACKETED = re.compile(r"^\[(?P<store>[^\]]+)\]\s*(?P<path>.*)$")


@dataclass(frozen=True)
class DsPath:
    """A location on a datastore, in whichever way it was written.

    `store` is the datastore's name; `path` is everything after it, with no leading or
    trailing slash. The root of a datastore is `path == ""`, which is a real location and
    not a missing value — `NFS-05:/` is where an upload with no directory lands.
    """

    store: str
    path: str = ""
    # `NFS-05:/ISOS/` — the trailing slash an operator writes when they mean *into this
    # directory*. Kept because it is the one answer that needs no round trip and holds even
    # where the browser cannot answer: on vSAN a directory is an object UUID with the name
    # you know hanging off it as a symlink, and asking "is there an entry called ISOS" gets
    # `no`.
    directory: bool = False

    @classmethod
    def parse(cls, text: str) -> DsPath:
        """Any of the three spellings, or a `UsageError` that shows all three."""
        raw = (text or "").strip()
        said_directory = raw.endswith("/")
        if not raw:
            raise UsageError("no datastore path given",
                             hint="NFS-05:/ISOS   ·   NFS-05/ISOS   ·   \"[NFS-05] ISOS\"")

        bracketed = _BRACKETED.match(raw)
        if bracketed:
            return cls(bracketed["store"].strip(), _tidy(bracketed["path"]),
                       directory=said_directory)

        # `NFS-05:/ISOS` and `NFS-05:ISOS` — the colon is unambiguous, so it wins over the
        # slash rule below and a datastore whose name contains a slash still works.
        if ":" in raw:
            store, _, rest = raw.partition(":")
            if not store.strip():
                raise UsageError(f"no datastore in {text!r}", hint="NFS-05:/ISOS")
            return cls(store.strip(), _tidy(rest), directory=said_directory)

        store, _, rest = raw.lstrip("/").partition("/")
        return cls(store.strip(), _tidy(rest), directory=said_directory)

    @property
    def vsphere(self) -> str:
        """`[NFS-05] ISOS/debian.iso` — what every vSphere API takes."""
        return f"[{self.store}] {self.path}".rstrip()

    @property
    def display(self) -> str:
        """`NFS-05:/ISOS/debian.iso` — what this tool prints, and can be typed back in."""
        return f"{self.store}:/{self.path}"

    @property
    def name(self) -> str:
        """The last segment, or the datastore's name at the root."""
        return self.path.rsplit("/", 1)[-1] if self.path else self.store

    @property
    def parent(self) -> DsPath:
        """The directory holding this. The root's parent is the root."""
        return DsPath(self.store, self.path.rsplit("/", 1)[0] if "/" in self.path else "")

    def child(self, name: str) -> DsPath:
        return DsPath(self.store, f"{self.path}/{name}".strip("/"))

    def __str__(self) -> str:
        return self.display


def _tidy(path: str) -> str:
    return path.strip().strip("/")


# What the browser calls each kind of file, and what this tool calls it. The class name is
# the fact — `IsoImageFileInfo` is how vCenter says "this is an ISO" — and a listing that
# says `iso` next to a name is the difference between a directory of files and a directory
# somebody can act on.
KINDS: tuple[tuple[type, str], ...] = (
    (vim.host.DatastoreBrowser.FolderInfo, "folder"),
    (vim.host.DatastoreBrowser.IsoImageInfo, "iso"),
    (vim.host.DatastoreBrowser.FloppyImageInfo, "floppy"),
    (vim.host.DatastoreBrowser.VmDiskInfo, "disk"),
    (vim.host.DatastoreBrowser.VmConfigInfo, "vmx"),
    (vim.host.DatastoreBrowser.VmSnapshotInfo, "snapshot"),
    (vim.host.DatastoreBrowser.VmNvramInfo, "nvram"),
    (vim.host.DatastoreBrowser.VmLogInfo, "log"),
)


def kind_of(info) -> str:
    for cls, name in KINDS:
        if isinstance(info, cls):
            return name
    return "file"


@dataclass(frozen=True)
class Entry:
    """One row of a listing.

    `friendly` is the name vSAN gives a folder. A vSAN datastore is not a filesystem
    pretending to be one — every VM is a directory named after an object UUID, and the names
    an operator knows exist only as symlinks beside them. Over SSH `ls -al` shows both; the
    browser API returns the UUID as `path` and the symlink as `friendlyName`, and a listing
    that prints only the first is twenty-one rows of hex.
    """

    path: DsPath
    kind: str
    size: int | None = None
    modified: datetime | None = None
    friendly: str = ""

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def label(self) -> str:
        """What to call it on screen: the friendly name where there is one."""
        return self.friendly or self.name

    @property
    def is_dir(self) -> bool:
        return self.kind == "folder"

    def as_json(self) -> dict:
        return {
            "name": self.name,
            # Both, always, and never merged: `name` is what the path is made of and what
            # every other command takes, `friendly_name` is what a person calls it. A
            # payload that carried only one of them would be wrong on one datastore type.
            "friendly_name": self.friendly or None,
            "path": self.path.display,
            "datastore_path": self.path.vsphere,
            "kind": self.kind,
            "size": self.size,
            "modified": self.modified.isoformat() if self.modified else None,
            "folder": self.is_dir,
        }


# One query per kind, and the catch-all last. This is not decoration: with only the generic
# `Query()` in the list, vCenter answers with a bare `FileInfo` for everything — every
# directory came back as a 4 KB file, and the hidden ones (`.vSphere-HA`, `.dvsData`) did
# not come back at all. The typed queries are what make the *type* part of the answer.
def _queries() -> list:
    browser = vim.host.DatastoreBrowser
    return [browser.FolderQuery(), browser.IsoImageQuery(), browser.FloppyImageQuery(),
            browser.VmDiskQuery(), browser.VmConfigQuery(), browser.VmSnapshotQuery(),
            browser.VmNvramQuery(), browser.VmLogQuery(), browser.Query()]


def _search_spec(details: bool = True):
    return vim.host.DatastoreBrowser.SearchSpec(
        details=vim.host.DatastoreBrowser.FileInfo.Details(
            fileType=True, fileSize=details, modification=details, fileOwner=False),
        sortFoldersFirst=True,
        query=_queries(),
    )


def _entries(store: str, result) -> list[Entry]:
    """One `SearchResults` — a folder and the files in it — as rows.

    `folderPath` comes back as `[NFS-05] ISOS` or `[NFS-05]`, so it is parsed rather than
    assumed: the trailing space on a root listing is exactly the kind of thing that turns
    into a path with a double slash in it three functions later.
    """
    base = DsPath.parse(str(result.folderPath))
    rows: list[Entry] = []
    for info in result.file or []:
        name = str(info.path)
        if name in (".", ".."):
            continue
        rows.append(Entry(
            path=base.child(name),
            kind=kind_of(info),
            size=getattr(info, "fileSize", None),
            modified=getattr(info, "modification", None),
            friendly=str(getattr(info, "friendlyName", "") or ""),
        ))
    # Folders first, then by name: a directory of forty VM folders and one ISO should not
    # bury the ISO, and `sortFoldersFirst` only orders what one search returned.
    # Sorted by the label rather than by the path: on vSAN the paths are UUIDs, and sorting
    # by them puts `vcsa` between two machines nobody has heard of.
    return sorted(rows, key=lambda row: (not row.is_dir, row.label.lower()))


def browse(session, datastore, path: DsPath, *, recursive: bool = False) -> list[Entry]:
    """What is at `path`, or everything under it.

    A missing directory is a `NotFound` naming what was asked for rather than the fault
    vCenter raises, which says `FileNotFound` and does not say where it was looking.
    """
    from . import ops

    browser = datastore.browser
    spec = _search_spec()
    try:
        # `quiet`: a search that finds nothing is this function's *answer* — it becomes a
        # `NotFound` the callers handle — and logging it at ERROR printed three red lines
        # through the middle of an upload that then succeeded.
        if recursive:
            results = ops.task(browser.SearchDatastoreSubFolders_Task(
                datastorePath=path.vsphere, searchSpec=spec), quiet=True)
            rows: list[Entry] = []
            for result in results or []:
                rows.extend(_entries(path.store, result))
            return rows
        return _entries(path.store, ops.task(browser.SearchDatastore_Task(
            datastorePath=path.vsphere, searchSpec=spec), quiet=True))
    except vim.fault.FileNotFound as exc:
        raise NotFound(f"no such directory: {path.display}") from exc
    except vim.fault.InvalidDatastore as exc:
        raise NotFound(f"{path.store} is not a datastore this host can read") from exc
    except TaskFailed as exc:
        # A search is a *task*, so a missing directory arrives as a failed task carrying
        # `FileNotFound` rather than as a raised fault — which made `mkdir` on a path whose
        # parent did not exist yet die at exit 5 while checking whether it was already
        # there. The two spellings vCenter uses are both here.
        detail = f"{exc} {getattr(exc, 'detail', '')}".lower()
        if "was not found" in detail or "filenotfound" in detail:
            raise NotFound(f"no such directory: {path.display}") from exc
        raise


def _named(rows: list[Entry], name: str) -> Entry | None:
    """The entry called `name` — by the name it is stored under *or* the one it is known by.

    On vSAN they differ: a directory is an object UUID and the name anybody uses is a
    symlink beside it, which the browser returns as `friendlyName`. Matching on the stored
    name alone made `upload … vsan01:/SPECIAL/` decide `SPECIAL` was a filename and PUT a
    file over a directory — vCenter answered *405 Method Not Allowed* — while the same
    command against NFS worked.
    """
    return next((row for row in rows if name in (row.name, row.friendly)), None)


def exists(session, datastore, path: DsPath) -> bool:
    """Whether one file or directory is there.

    Asked of the *parent*, because searching a file path returns the file's own folder on
    some builds and a fault on others — listing the directory and looking for the name is
    the answer that means the same thing everywhere.
    """
    if not path.path:
        return True                      # the root of a mounted datastore always exists
    try:
        return _named(browse(session, datastore, path.parent), path.name) is not None
    except NotFound:
        return False


def mkdir(session, datastore, path: DsPath, *, parents: bool = True) -> DsPath:
    """Create a directory. Doing it twice is not an error.

    `createParentDirectories` is on by default because the operation an operator means by
    `mkdir NFS-05:/ISOS/linux` is that whole path, and the version that refuses halfway
    leaves them running two commands to get one directory.
    """
    from . import ops

    if not path.path:
        raise UsageError("a datastore's root already exists",
                         hint="name a directory: NFS-05:/ISOS")
    manager = session.content.fileManager
    datacenter = ops._datacenter_of(session, datastore)
    try:
        manager.MakeDirectory(name=path.vsphere, datacenter=datacenter,
                              createParentDirectories=parents)
        log.info(f"mkdir {path.display}")
    except vim.fault.FileAlreadyExists:
        log.info(f"mkdir {path.display} — already there")
    except vim.fault.CannotCreateFile as exc:
        raise TaskFailed(f"could not create {path.display}",
                         detail=str(getattr(exc, "msg", exc))) from exc
    return path


@dataclass
class Progress:
    """How far an upload has got, for whoever is drawing the bar — and where it landed.

    `target` is filled in before the first byte leaves, because the caller cannot work it
    out: `NFS-05:/ISOS` may be the directory to put the file in or the name to write, and
    which one it is is a question for the datastore rather than for the string.
    """

    total: int
    sent: int = 0
    target: DsPath | None = None

    @property
    def percent(self) -> float:
        return 100.0 * self.sent / self.total if self.total else 0.0


def upload(session, datastore, local: Path, path: DsPath, *,
           force: bool = False, store_type: str = "",
           on_progress: Callable[[Progress], None] | None = None) -> Progress:
    """PUT a local file into a datastore directory.

    The transport is vCenter's own file endpoint rather than an NFC lease: a lease is for
    the disks of a VM being imported, and this is a file going into a folder. vCenter
    proxies it to a host that has the datastore mounted, so this works from wherever the
    tool is run rather than only from a machine on the storage network.

    Overwriting is refused unless asked for. The endpoint will happily replace a file, and
    the file it replaces might be the ISO a running VM is booted from.
    """
    import httpx

    local = Path(local).expanduser()
    if not local.is_file():
        raise UsageError(f"no such file: {local}")

    target = lands_at(session, datastore, local, path)
    refuse_a_file_at_a_vsan_root(store_type, target)
    # Belt and braces: a caller that did not create the directory itself still gets one,
    # rather than relying on the endpoint's own silent `mkdir -p`.
    ensure_directory(session, datastore, target)
    if not force and exists(session, datastore, target):
        raise UsageError(
            f"{target.display} is already there",
            detail="an upload that overwrites is the one that replaces a mounted ISO",
            hint="--force to replace it, or upload under another name",
        )

    datacenter = _datacenter_name(session, datastore)
    size = local.stat().st_size
    progress = Progress(total=size, target=target)
    url = f"https://{session.env.host}/folder/{target.path}"
    params = {"dcPath": datacenter, "dsName": target.store}
    headers = {
        "Content-Type": "application/octet-stream",
        # vCenter refuses a chunked upload here, exactly as it does on the NFC leg.
        "Content-Length": str(size),
        "Cookie": session.si._stub.cookie,
    }

    def watched() -> Iterator[bytes]:
        with local.open("rb") as handle:
            while chunk := handle.read(CHUNK):
                progress.sent += len(chunk)
                if on_progress:
                    on_progress(progress)
                yield chunk

    log.info(f"upload {local} → {target.display} ({size} bytes)")
    with httpx.Client(verify=not session.env.insecure, timeout=httpx.Timeout(30.0, write=600.0, read=600.0)) as client:
        response = client.put(url, params=params, headers=headers, content=watched())
    if response.status_code not in (200, 201):
        raise TaskFailed(
            f"could not upload {local.name} to {target.display}",
            # The body says which of the several reasons it was — no space, no such
            # directory, read-only mount — and the status code says none of them.
            detail=f"HTTP {response.status_code} {response.reason_phrase} · "
                   f"{response.text.strip()[:160]}",
        )
    return progress


def refuse_a_file_at_a_vsan_root(store_type: str, target: DsPath) -> None:
    """vSAN keeps files inside a folder, never loose at the root.

    Every folder on a vSAN datastore is its own object — a VM's home namespace, or one made
    for the purpose — and a file written beside them belongs to none of them. vCenter takes
    the whole upload before it decides that, and answers **HTTP 500 with an empty body**, so
    a gigabyte of ISO fails a minute in with nothing that says why.

    Knowable in advance, so it is answered in advance: the type is on the datastore's row
    and the target's parent is either the root or it is not.
    """
    if str(store_type).lower() != "vsan" or target.parent.path:
        return
    # One line, and the fix under it. The explanation — Broadcom's own sentence about the
    # VM home folder and the policy an uploaded vmdk inherits — is on the website's vSAN
    # reference, where somebody reading about vSAN meets it. A refusal is read in a hurry.
    raise UsageError(
        "vSAN does not allow uploading to the root directory",
        hint=f"zcli-vsphere datastore files mkdir {target.store}:/ISOS",
    )


def ensure_directory(session, datastore, target: DsPath) -> DsPath | None:
    """Make the directory a file is about to go into, and say which one was made.

    vCenter's file endpoint creates missing directories on its own, which is convenient and
    silent: `upload x.ova NFS-02:/nonexistent/file.ova` worked, said nothing about the
    directory, and printed three "was not found" errors from the probes on the way. Doing
    it deliberately means the operator is told — a folder appearing on a shared datastore
    is a change worth one line — and it is the same `mkdir` the command offers, parents
    included.

    Returns the directory it created, or `None` when there was nothing to do.
    """
    parent = target.parent
    if not parent.path or exists(session, datastore, parent):
        return None
    mkdir(session, datastore, parent)
    return parent


def lands_at(session, datastore, local: Path, path: DsPath) -> DsPath:
    """Where a file being uploaded to `path` actually ends up.

    Public, and asked by the dry run as well as by the upload: they had a rule each — the
    dry run guessed from whether the local name ended with the last segment — so the plan
    and the transfer could name different files.
    """
    return (path.child(Path(local).name)
            if _looks_like_a_directory(session, datastore, path) else path)


def _looks_like_a_directory(session, datastore, path: DsPath) -> bool:
    """Whether `NFS-05:/ISOS` names the folder to put the file in or the file itself.

    Three answers, in order of how much they cost: a trailing slash says so outright, the
    root always is one, and anything else is asked of the datastore — because guessing from
    the presence of a dot in the last segment gets `.../v1.2` wrong.
    """
    if path.directory or not path.path:
        return True
    try:
        rows = browse(session, datastore, path.parent)
    except NotFound:
        return False
    match = _named(rows, path.name)
    return match.is_dir if match else False


def _datacenter_name(session, datastore) -> str:
    from . import ops

    return ops._datacenter_of(session, datastore).name


def total_size(rows: list[Entry]) -> int:
    return sum(row.size or 0 for row in rows if not row.is_dir)


@dataclass
class Walk:
    """The result of walking a datastore: the rows, and what was left unopened."""

    rows: list[tuple[int, Entry]] = field(default_factory=list)
    unopened: list[Entry] = field(default_factory=list)
    searched: int = 0

    @property
    def entries(self) -> list[Entry]:
        return [entry for _depth, entry in self.rows]


# How many folders are read at once. A search is a round trip that waits — the same shape
# as mounting a share on four hosts, which `mounts` has run in parallel since it was
# written. Eight takes a vSAN datastore's 92 folders from 48 seconds to about 8.
FAN_OUT = 8


def tree(session, datastore, path: DsPath, *, depth: int = 2, workers: int = FAN_OUT,
         on_progress: Callable[[int, int], None] | None = None) -> Walk:
    """`Walk` of everything under `path`, a level at a time, to a depth.

    Not `SearchDatastoreSubFolders_Task`, which is the obvious call and the wrong one on
    anything large: it walks the whole subtree in a single task with no depth argument and
    no progress, so against a vSAN datastore holding twenty-one VMs it is one call that
    takes minutes and prints nothing — measured at 4.6 s for *one* VM's folder. A reader
    cannot tell that from a hang, and the report was exactly that.

    So: one search per folder, a level at a time, `workers` of them at once, reporting after
    each. `depth=0` means no limit, and it is the caller's job to have said so. A folder the
    depth stops at is not silently dropped — it comes back in `unopened`, so the command can
    say how much of the datastore it did not look at.
    """
    import concurrent.futures

    found: dict[str, list[Entry]] = {}
    walk = Walk()
    level = [path]
    at = 0

    while level and (not depth or at < depth):
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            answers = list(pool.map(
                lambda where: (where, browse(session, datastore, where)), level))
        following: list[DsPath] = []
        for where, rows in answers:
            found[where.path] = rows
            walk.searched += 1
            following.extend(entry.path for entry in rows if entry.is_dir)
            if on_progress:
                on_progress(walk.searched, sum(len(item) for item in found.values()))
        level = following
        at += 1

    # Depth-first from what the levels collected, so the rows read as the tree they are.
    def order(where: DsPath, level_at: int) -> None:
        for entry in found.get(where.path, []):
            walk.rows.append((level_at, entry))
            if not entry.is_dir:
                continue
            if entry.path.path in found:
                order(entry.path, level_at + 1)
            else:
                walk.unopened.append(entry)

    order(path, 0)
    return walk


__all__ = ["CHUNK", "DsPath", "Entry", "Progress", "Walk", "browse", "ensure_directory",
           "exists", "kind_of", "lands_at", "mkdir", "refuse_a_file_at_a_vsan_root",
           "total_size", "tree", "upload"]
