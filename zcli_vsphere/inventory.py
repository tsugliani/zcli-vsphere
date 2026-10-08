"""Fetching rows for a type, and turning what the operator typed into objects.

Every command that takes a name goes through :func:`resolve`, which accepts a name, an
inventory path, a moref, or a glob — and refuses to guess when a bare name is ambiguous.
vSphere allows duplicate names across folders and datacenters, so silently taking the
first match is how the wrong VM gets destroyed.

What counts as "the name" is :func:`names_the_same`, and it is deliberately the *only*
answer to that question in the tool. Commands used to carry their own: `host vmknics`
accepted `esxi11` for `esxi11.cloud.zpod.io` and `host info` did not, so the same host had
two spellings depending on which subcommand you reached for.
"""

from __future__ import annotations

import fnmatch
import re
import threading
import time
from contextlib import contextmanager

from pyVmomi import vim

from . import telemetry
from .errors import Ambiguous, NotFound, UsageError
from .log import mod
from .objects import (
    TYPES,
    ObjectType,
    enrich_datastores,
    enrich_networks,
    enrich_pods,
    enrich_switches,
    enrich_vapps,
    short_host,
)

log = mod("inventory")

# Types with no collector call behind them: the vCenter is built from the session, and a
# standard vSwitch from every host's network config. `rows_for` builds each one and `prime`
# leaves both alone.
SYNTHETIC = ("vc", "vss")

# vSphere issues morefs with a fixed set of type prefixes. Matching on shape alone is
# not enough: a pattern like ``[a-z]+-\d+`` also matches ordinary names such as
# "zbox-01", which would then never resolve. Only these prefixes count.
MOREF_PREFIXES = (
    "vm", "host", "group", "domain", "resgroup", "datastore", "network",
    "dvportgroup", "vds", "datacenter", "storagepod", "folder", "session", "task",
)
MOREF_RE = re.compile(r"^(?:" + "|".join(MOREF_PREFIXES) + r")-[a-z]?\d+$")


def is_moref(ref: str) -> bool:
    return bool(MOREF_RE.match(ref))


def is_path(ref: str) -> bool:
    """Absolute, or relative to the datacenter — ``vm/prod/zbox-01`` is a path too."""
    return "/" in ref


def is_glob(ref: str) -> bool:
    return any(ch in ref for ch in "*?[")


def names_the_same(name: str, ref: str) -> bool:
    """The one rule for "did the operator mean this object by that name".

    An object's ``name`` in vCenter is whatever it was *registered* as, and that is not a
    property of the object — it is a property of whoever added it. The same ESXi host is
    ``esxi11.cloud.zpod.io`` on one vCenter and ``192.0.2.50`` on another, because one
    lab was built with DNS and the other was not. So a rule of the form "hosts are FQDNs,
    strip the domain" is wrong twice over: it is not true of every estate, and it is not
    true of every type — a VM, a datastore or a portgroup can be registered with a dotted
    name just as easily.

    Hence: the registered name exactly, or — when the registered name is a dotted
    *hostname* — the part before the first dot. ``short_host`` is what draws that line, and
    it exists because the naive split turns ``192.0.2.50`` into ``192`` and makes the
    resolver claim a host by three characters of its address. It refuses to shorten a name
    whose first label is all digits, so an IP-registered host answers to its address and to
    nothing shorter.

    Exact beats short, and this is only reached when nothing matched exactly: a host really
    registered as ``esxi11`` is that host, not a candidate alongside
    ``esxi11.cloud.zpod.io``. Two hosts registered ``esxi11.a.io`` and ``esxi11.b.io`` both
    answer to ``esxi11`` and stay ambiguous, which is `resolve`'s existing refusal to guess.
    """
    return bool(name) and short_host(name) == ref


_cache_only = threading.local()


@contextmanager
def cache_only():
    """Inside this block, `rows_for` answers from cache and never builds one.

    For the detail page's first paint, which runs on the UI thread. Reading a warm cache
    there is free and worth doing; building a cold one is a round trip taken where a round
    trip freezes the interface, and the first page of a session is exactly when the cache
    is cold.

    Thread-local on purpose. The worker filling the same page is inside no such block, so
    it builds whatever it needs — the restriction belongs to the thread that must not
    wait, not to the operation.
    """
    _cache_only.on = True
    try:
        yield
    finally:
        _cache_only.on = False


def only_cached() -> bool:
    """Whether this thread is inside :func:`cache_only`.

    Read by `Session.collect_for` as well as by `rows_for`. Guarding only `rows_for` left
    the hole this was written to close: a page's first paint that reaches for a *property*
    rather than for a listing — the datastore page asks every VM on the store for its
    `layoutEx` — went straight to the wire on the UI thread, and the guard that says the
    first paint touches nothing passed for two releases because the fixture's VM rows
    carried no managed object for it to ask about.
    """
    return getattr(_cache_only, "on", False)


def rows_for(session, tag: str) -> list[dict]:
    """Cached rows for one type, each carrying ``path`` and ``tag``.

    ``vm`` and ``tpl`` share ``vim.VirtualMachine``; they are split on
    ``config.template`` so one collector call serves both.
    """
    # The vCenter is built, not collected: there is no managed object for it, so handing
    # its descriptor to a property collector asks vSphere for `vim.Folder` and gets every
    # folder on the estate. Special-cased here rather than left out of the registry, so
    # every surface that walks TYPES — the explorer's index, `find --type`, the tree —
    # sees it like any other type.
    if tag == "vc":
        return [vcenter_row(session)]

    # And a standard vSwitch, for the same reason and with the same shape: vCenter has no
    # managed object for one — it is a stanza in each host's network config — so the rows
    # are built from the hosts. Cached like every other type, because the network view asks
    # for them every time it draws and a per-host read is what makes that slow.
    if tag == "vss":
        def switch_rows() -> list[dict]:
            from . import switches

            return switches.rows(session)

        if getattr(_cache_only, "on", False):
            return session.cached(tag)
        return session.cached(tag, switch_rows)

    spec = _spec(tag)

    def build() -> list[dict]:
        return _finish(session, tag, session.collect(spec.vim_type, spec.props))

    if getattr(_cache_only, "on", False):
        # Whatever is already built, and no more.
        return session.cached(tag)
    return session.cached(tag, build)


def _finish(session, tag: str, rows: list[dict]) -> list[dict]:
    """Everything a type needs after its collector call: split, filter, enrich, sort.

    Separate from the call so that several types can be *collected* concurrently and
    finished one at a time. The finishing is local work and touches shared state — the
    session's path index — so it stays on one thread; the calls are what the window waits
    for, and they are what overlaps.
    """
    with telemetry.span(f"finish.{tag}"):
        # `Session.collect` already logs the SOAP call — its type, property count and row
        # count. This line deliberately says only what that one cannot: the *tag*, since
        # `vm` and `tpl` share one collector call and are split here, and the total elapsed
        # time, which includes the path resolution and the per-type enrichment below and is
        # therefore the number that answers "why was that screen slow".
        started = time.monotonic()
        if tag == "vm":
            rows = [r for r in rows if not r.get("config.template")]
        elif tag == "tpl":
            rows = [r for r in rows if r.get("config.template")]
        elif tag == "pg":
            rows = enrich_networks(session, rows)
        elif tag == "vds":
            rows = enrich_switches(session, rows)
        elif tag == "ds":
            rows = enrich_datastores(session, rows)
        elif tag == "pod":
            rows = enrich_pods(session, rows)
        elif tag == "va":
            rows = enrich_vapps(session, rows)
        elif tag == "f":
            # StoragePod subclasses Folder, exactly as VirtualApp subclasses ResourcePool,
            # so a folder view hands back every datastore cluster as well — and the tree
            # drew each one twice, once per type.
            rows = [r for r in rows if not isinstance(r["obj"], vim.StoragePod)]
        elif tag == "rp":
            # A VirtualApp is a ResourcePool subclass; listing pools should not double
            # up on vApps, which have their own type and their own view.
            vapps = {r["moref"] for r in session.collect(TYPES["va"].vim_type, ("name",))}
            rows = [r for r in rows if r["moref"] not in vapps]

        for row in rows:
            row["path"] = session.path(row["moref"])
            row["tag"] = tag
        rows.sort(key=lambda r: r.get("name", "").lower())
        if tag == "pg":
            # Portgroups read as a list of switches, not as one alphabet: what you are
            # looking for is "the networks on this switch", and a name-sorted list
            # interleaves two switches that have nothing to do with each other. Standard
            # portgroups sort last, since they belong to no distributed switch.
            rows.sort(key=lambda r: (r.get("_switch") or "￿", r.get("name", "").lower()))
        if not rows:
            # Legitimate on a small vCenter and a symptom on a large one; either way the
            # reader should not have to infer it from a missing line.
            log.info(f"{tag}: no objects — this vCenter has none, or the account cannot see them")
        else:
            log.debug(f"{tag}: {len(rows)} rows ready in {time.monotonic() - started:.2f}s")
        return rows


def prime(session, tags) -> None:
    """Collect several types at once, so the window waits for one of them rather than all.

    Nine collections is nine `CreateContainerView` / `RetrievePropertiesEx` /
    `Destroy` triples, each ~110 ms against a provider vCenter and every one of them
    waiting on the last: a second of dark terminal at startup for calls that have nothing
    to say to each other.

    Only the calls overlap. The finishing runs one type at a time on this thread, because
    it writes to the session's path index and the enrichment for some types issues calls
    of its own — parallelism there would buy little and would have to be reasoned about.
    Measured against a four-host provider vCenter: 1437 ms serial, ~510 ms overlapped,
    with the object set and every property identical across repeated runs.

    Nothing is forced: a type already in the cache is skipped, and a type whose call fails
    is left for `rows_for` to retry and report in the usual way.
    """
    from concurrent.futures import ThreadPoolExecutor

    # A session with no SOAP endpoint has nothing to batch: its rows are built from a
    # recording or a fixture table, not collected, and `rows_for` builds them per tag
    # the way that session intends. Asking its collector would be asking the one method
    # such a session keeps deliberately loud. Absent means no: only the real `Session`
    # declares the wire, and a test's five-line stand-in should not have to know that
    # priming exists to stay out of its way.
    if not getattr(session, "supports_updates", False):
        return

    # The synthetic types are built rather than collected — the vCenter from the session,
    # a standard vSwitch from every host's network config — so there is no collector call
    # to overlap. Priming one anyway asked vSphere for `vim.HostSystem` and finished the
    # hosts *as switches*: rows tagged `vsw` carrying a host's name and moref, which the
    # search pane then refused as duplicate keys.
    wanted = [t for t in dict.fromkeys(tags)
              if t not in SYNTHETIC and not session.cached(t)]
    if not wanted:
        return

    # `vm` and `tpl` are one collector call split two ways; asking for both would fetch
    # every VM twice.
    by_call: dict[tuple, list[str]] = {}
    for tag in wanted:
        spec = _spec(tag)
        by_call.setdefault((spec.vim_type, tuple(spec.props)), []).append(tag)

    def fetch(call):
        (vim_type, props), _tags = call
        return call, session.collect(vim_type, props)

    with telemetry.span("inventory.prime") as here:
        here.items = len(wanted)
        raw: dict = {}
        if hasattr(session, "collect_many"):
            # One multi-type view, one RetrievePropertiesEx. The thread pool this
            # replaces overlapped nine calls that had nothing to say to each other —
            # true, and still nine round trips; the collector takes a property spec per
            # type against one view, so the honest number is one.
            raw = session.collect_many(list(by_call))
        else:
            # A fixture session answers `cached()` before this runs; anything else that
            # lacks the batched read still gets the overlapped calls.
            with ThreadPoolExecutor(max_workers=5, thread_name_prefix="prime") as pool:
                for call, rows in pool.map(fetch, list(by_call.items())):
                    raw[call[0]] = rows

        for (key, tags_for_call) in by_call.items():
            rows = raw.get(key)
            if rows is None:
                continue
            for tag in tags_for_call:
                # A copy per tag: `vm` and `tpl` finish from the same rows and each
                # stamps its own tag onto them.
                finished = _finish(session, tag, [dict(r) for r in rows])
                session.cached(tag, lambda ready=finished: ready)
    log.debug(f"primed {', '.join(wanted)}")


def vcenter_row(session) -> dict:
    """The vCenter, as a row.

    Built rather than collected: vSphere has no managed object for "the vCenter", so there
    is nothing to hand a property collector. What it knows comes from two places that are
    already in hand — the environment it connected with, and the `about` on the session —
    so this costs no round trip and works on a fixture session as well as a live one.
    """
    about = getattr(getattr(session, "content", None), "about", None)
    env = getattr(session, "env", None)
    host = getattr(env, "host", "") or "vCenter"
    return {
        "moref": "vcenter",
        "name": host,
        "path": "/",
        "tag": "vc",
        "obj": None,
        "env": getattr(env, "name", ""),
        "user": getattr(env, "user", ""),
        "port": getattr(env, "port", 443),
        "insecure": bool(getattr(env, "insecure", False)),
        "about.name": getattr(about, "name", ""),
        "about.fullName": getattr(about, "fullName", ""),
        "about.version": getattr(about, "version", ""),
        "about.build": str(getattr(about, "build", "") or ""),
        "about.apiVersion": getattr(about, "apiVersion", ""),
        "about.osType": getattr(about, "osType", ""),
    }


def all_rows(session, tags=None) -> list[dict]:
    """Rows across several types, for search and ``ls``.

    Primed first: this is the cold path under `resolve` and every tree listing, and it
    walked the types one collector call at a time — `related` paid its whole 40-round-trip
    bill here, before the function that carries its name ever ran.
    """
    prime(session, tuple(tags or TYPES))
    out: list[dict] = []
    for tag in tags or TYPES:
        out.extend(rows_for(session, tag))
    return out


def resolve(session, ref: str, tag: str | tuple[str, ...] | None = None, *,
            many: bool = False) -> list[dict]:
    """Resolve one reference to rows.

    Order is moref, absolute path, relative path, glob, then name — stopping at the
    first form that parses. ``many=False`` makes an ambiguous bare name an error.

    ``tag`` may be several: `vm export` takes a VM **or** a template, because a template
    on a vCenter is a `VirtualMachine` with a flag set and `ExportVm` works on one — and
    exporting a golden image is the reason somebody has one. Naming both is not the same
    as passing `None`, which would let a host or a datastore of the same name match.
    """
    if not ref:
        raise UsageError("no object given")

    tags = tuple(tag) if isinstance(tag, (tuple, list)) else (tag,) if tag else tuple(TYPES)
    candidates = all_rows(session, tags)

    # An exact moref first, whatever its shape. `is_moref` knows vSphere's `vm-18`; it
    # does not know `vcenter`, the moref this tool mints for the vCenter's own row — so a
    # hit on that row from another environment's index connected, asked for "vcenter" by
    # name, and was told there was no object named that. The row is in `candidates` under
    # that moref; equality is the test, and a name that happens to equal a moref falls
    # through to the name lookup as it always did.
    hits = [r for r in candidates if r["moref"] == ref]
    if hits:
        return hits

    if is_path(ref) or is_glob(ref):
        wanted = _absolute(session, ref)
        if is_glob(wanted):
            hits = [r for r in candidates if fnmatch.fnmatchcase(r["path"], wanted)]
            if not hits:
                raise NotFound(f"nothing matches {ref}")
            return hits
        hits = [r for r in candidates if r["path"] == wanted.rstrip("/")]
        if hits:
            return hits
        # Which vCenter was actually searched. Reported: a path copied from one
        # environment, run against the default, and the message said "no object at
        # /dc-a/vm/Discovered virtual machine/thing" without ever saying where it looked —
        # so it read as "your path is wrong" when the path was right and the vCenter was
        # not. The name-based error a few lines down has always said `on <env>`.
        raise NotFound(
            f"no object at {wanted} on {session.env.name}",
            near=_near(candidates, wanted.rsplit("/", 1)[-1]),
            hint=_elsewhere(session, wanted),
        )

    hits = [r for r in candidates if r.get("name") == ref]
    if not hits:
        hits = [r for r in candidates if names_the_same(r.get("name") or "", ref)]
    if not hits:
        raise NotFound(
            f'no object named "{ref}" on {session.env.name}', near=_near(candidates, ref)
        )
    if len(hits) > 1 and not many:
        raise Ambiguous(
            f'{len(hits)} objects named "{ref}" on {session.env.name}',
            candidates=[(h["moref"], h["path"], _extra(h)) for h in hits],
            hint="disambiguate with an inventory path or a moref",
        )
    return hits


def await_object(session, ref: str, tag: str, *, timeout: float = 30.0) -> dict:
    """Resolve something that was just created, allowing for propagation delay.

    A standard portgroup added through ``HostNetworkSystem`` appears in the host's config
    immediately but takes a moment to show up as a ``vim.Network`` in vCenter's inventory.
    Invalidating the cache is not enough — the object genuinely is not there yet.
    """
    import time as _time

    deadline = _time.monotonic() + timeout
    last: Exception | None = None
    while _time.monotonic() < deadline:
        session.invalidate(tag)
        try:
            return resolve_one(session, ref, tag)
        except NotFound as exc:
            last = exc
            _time.sleep(1.0)
    raise last or NotFound(f"{ref} did not appear within {timeout:.0f}s")


def _elsewhere(session, wanted: str) -> str:
    """"That path is on another vCenter" — from the local index, without connecting.

    The first segment of an inventory path is a datacenter, and a datacenter name belongs
    to one vCenter in practice. When an index for another environment holds that path, say
    so: the answer to "no object at /lab-dc01/vm/thing" is nearly always `-e cloud`, and
    working that out by hand means opening `env list` and guessing.
    """
    try:
        from . import index as index_mod
        from .config import load as load_config

        tail = wanted.rsplit("/", 1)[-1]
        for name in load_config().environments:
            if name == session.env.name:
                continue
            entry = index_mod.load(name)
            if not entry.written:
                continue
            if any(row.get("path") == wanted for row in entry.rows):
                return f"that path is on {name} — add -e {name}"
            # A weaker but still useful answer: the datacenter is theirs, the object is
            # not. Says which vCenter to look on without claiming the object is there.
            root = wanted.split("/")[1] if wanted.count("/") > 1 else ""
            if root and any(row.get("path", "").startswith(f"/{root}/")
                            for row in entry.rows):
                return (f"{root} is a datacenter on {name}, and {tail} is not in its "
                        f"index — try -e {name}, or refresh with zcli-vsphere index")
    except Exception:  # noqa: BLE001 - a hint is never worth an exception
        pass
    return ""


def resolve_one(session, ref: str, tag: str | None = None) -> dict:
    hits = resolve(session, ref, tag)
    if len(hits) > 1:
        raise Ambiguous(
            f"{len(hits)} objects match {ref}",
            candidates=[(h["moref"], h["path"], _extra(h)) for h in hits],
            hint="this command takes exactly one object",
        )
    return hits[0]


def ls(session, path: str) -> list[dict]:
    """One level of the path tree, govc-style. Distinct from search: no recursion."""
    wanted = _absolute(session, path).rstrip("/") or "/"
    by_path = {r["path"]: r for r in all_rows(session)}

    if wanted == "/":
        depth = 1
    else:
        known = wanted in by_path or any(
            p.startswith(wanted + "/") for p in by_path
        )
        if not known and not is_glob(wanted):
            raise NotFound(f"no such path: {wanted}")
        depth = wanted.count("/") + 1

    prefix = "" if wanted == "/" else wanted + "/"
    out = [
        r
        for p, r in by_path.items()
        if p.startswith(prefix) and p.count("/") == depth and p != wanted
    ]
    out += _held_by(session, by_path.get(wanted), {r["moref"] for r in out})
    out += _vapps_in(session, by_path.get(wanted), {r["moref"] for r in out})
    out += _on_switch(session, by_path.get(wanted), {r["moref"] for r in out})
    out.sort(key=lambda r: (not TYPES[r["tag"]].container, r.get("name", "").lower()))
    return out


def _vapps_in(session, row: dict | None, already: set[str]) -> list[dict]:
    """The vApps a VM folder holds, which no path walk can find either.

    A vApp lives in two hierarchies at once, and this tool builds its path from the
    compute one — `/dc/host/Cluster/Resources/zpod-cloud`, because that is what it draws
    against. In VMs & Folders it sits in a folder, which is where the vSphere client shows
    it and where anybody looking for it would walk. No prefix walk down `/dc/vm/…` can
    reach a path that starts `/dc/host/…`, so `ls` of a folder holding six vApps listed
    the one sub-folder and stopped.

    `parentFolder` is the edge the path does not carry, and it is collected for exactly
    this.
    """
    if row is None or row.get("tag") not in ("f", "dc"):
        return []
    here = row.get("moref")
    if not here:
        return []
    try:
        vapps = rows_for(session, "va")
    except Exception:  # noqa: BLE001 - a listing must survive one type failing
        return []
    return [r for r in vapps
            if r["moref"] not in already
            and getattr(r.get("parentFolder"), "_moId", None) == here]


def _on_switch(session, row: dict | None, already: set[str]) -> list[dict]:
    """The portgroups on a switch, which no path walk can find either.

    A portgroup's inventory path is the network folder's — `/dc/network/…` — whichever
    switch it is on, and a standard vSwitch has no inventory path at all: its row is
    synthesised under the host that runs it. So `ls` of either switch listed nothing, on a
    switch carrying eight portgroups.

    The same relationship the network tree and the explorer draw, through the one matcher
    they share — `switches.portgroup_children` — so a standard portgroup on several hosts
    hangs under each host's copy of the switch here too, not only under the first.
    """
    from . import switches

    if row is None or row.get("tag") not in ("vds", "vss"):
        return []
    try:
        rows = rows_for(session, "pg")
    except Exception:  # noqa: BLE001 - a listing must survive one type failing
        return []
    return [item for item in switches.portgroup_children(row, rows)
            if item["moref"] not in already]


def _held_by(session, row: dict | None, already: set[str]) -> list[dict]:
    """The VMs a resource pool or vApp holds, which no path walk can find.

    A VM has one inventory path and it is the folder's — `/dc/vm/…`. Its pool is the other
    hierarchy, so `ls` of a resource pool listed the child pools and vApps underneath it and
    stopped, on a pool holding seventy VMs. The pool row already carries them: `vm` is one
    of the properties collected for it, because the TUI's page needs the same list.

    Only pools and vApps. A cluster holds its VMs through its root pool, and listing them
    against the cluster as well would print every VM twice on the way down.
    """
    if row is None or row.get("tag") not in ("rp", "va"):
        return []
    held = {getattr(ref, "_moId", None) for ref in (row.get("vm") or [])}
    held.discard(None)
    if not held:
        return []
    out = []
    for tag in ("vm", "tpl"):
        try:
            out += [r for r in rows_for(session, tag)
                    if r["moref"] in held and r["moref"] not in already]
        except Exception:  # noqa: BLE001 - a listing must survive one type failing
            continue
    return out


def search(session, query: str, tags=None) -> dict[str, list[dict]]:
    """Group live results by type. Grouping is the point: a query that hits seven kinds
    of object should show all seven, not bury the network under six VMs."""
    query = query.strip().lower()
    # Everything the loop below will ask for, fetched as one batched read first — a
    # search that walked the types one `collect` at a time was 23 collector calls for
    # one query, and every one of them had the same nothing to say to the others.
    prime(session, tuple(tags or TYPES))
    grouped: dict[str, list[dict]] = {}
    for tag in tags or TYPES:
        hits = []
        for row in rows_for(session, tag):
            if matches(session, row, query):
                hits.append(row)
        if hits:
            grouped[tag] = hits
    return grouped


def _matches(row: dict, field: str, query: str) -> bool:
    value = row.get(field)
    return bool(value) and query in str(value).lower()


def _hex_only(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch in "0123456789abcdef")


def looks_like_a_mac(query: str) -> bool:
    """Is this query worth reading virtual hardware for?

    MAC addresses are not on the collected row — they live in
    ``config.hardware.device`` — so matching one costs a call that no other filter needs.
    The test is deliberately narrow: colons and hyphens stripped, what is left must be hex
    and at least four digits long, so ``ssd`` and ``esxi11`` never reach it while ``00:50:56``
    and ``005056`` both do.

    A dot is *not* a separator here. Accepting one makes ``10.60.60.12`` look like a MAC —
    it is all digits once the dots go — and an address is the other thing an operator types
    into this box. Cisco's ``0050.5691.2e92`` form loses out, which is the right trade in a
    tool where IP searches are constant and that notation is rare.
    """
    stripped = query.replace(":", "").replace("-", "").strip()
    return len(stripped) >= 4 and stripped == _hex_only(stripped)


def macs(session) -> dict[str, list[str]]:
    """moref -> the MAC addresses of its NICs, read once per session.

    One collector call for every VM's hardware, built the first time somebody searches for
    a MAC and cached after — the same bargain as every other view. Doing it up front would
    make every session pay for a payload that most never look at; doing it per VM would be
    a round trip each, which is the one thing this tool does not do.
    """

    def build() -> list[dict]:
        rows = session.collect(vim.VirtualMachine, ("config.hardware.device",))
        return [
            {
                "moref": row["moref"],
                "macs": [
                    device.macAddress.lower()
                    for device in (row.get("config.hardware.device") or [])
                    if isinstance(device, vim.VirtualEthernetCard) and device.macAddress
                ],
            }
            for row in rows
        ]

    return {row["moref"]: row["macs"] for row in session.cached("_macs", build)}


def matches(session, row: dict, query: str) -> bool:
    """Does this row match a filter query? The one rule every filter in the tool uses.

    Each type's ``search_fields`` — the name, plus a VM's address and guest hostname, never
    the inventory path — and for a VM a MAC address as well, which is what you have in your
    hand when a switch port or a DHCP lease is what led you here.
    """
    if not query:
        return True
    # The moref, exactly. It is one of the things most often *in hand* — a task, an alarm,
    # a log line and every `--json` payload carry one — and "which object is vm-1040, and
    # where does it live" was the one question this search could not answer.
    #
    # Exact rather than substring: `vm-10` would otherwise pull in `vm-1040` and every
    # other VM that starts with it, on a query whose whole point is that it identifies one
    # object. A name is matched loosely because a name is remembered loosely.
    if is_moref(query) and str(row.get("moref", "")).lower() == query:
        return True
    spec = _spec(row.get("tag", ""))
    if any(_matches(row, field, query) for field in spec.search_fields):
        return True
    if row.get("tag") not in ("vm", "tpl") or not looks_like_a_mac(query):
        return False
    needle = _hex_only(query)
    return any(needle in _hex_only(mac) for mac in macs(session).get(row["moref"], ()))


def _absolute(session, ref: str) -> str:
    """Expand a relative path against the environment's datacenter, so
    ``vm/prod/zbox-01`` works the way it does in govc."""
    if ref.startswith("/"):
        return ref
    datacenter = session.datacenter_name()
    return f"/{datacenter}/{ref}" if datacenter else "/" + ref


def _near(rows: list[dict], name: str, limit: int = 3) -> list[str]:
    """Cheap nearest-name suggestions. A blank 'not found' wastes a round trip of the
    operator's attention; the usual cause is a typo or the wrong environment."""
    import difflib

    names = [r.get("name", "") for r in rows if r.get("name")]
    return difflib.get_close_matches(name, names, n=limit, cutoff=0.5)


def _extra(row: dict) -> str:
    state = row.get("runtime.powerState")
    if state:
        return "on" if state == "poweredOn" else "off"
    return row.get("tag", "")


def _spec(tag: str) -> ObjectType:
    if tag not in TYPES:
        raise UsageError(
            f"unknown type: {tag}", hint="types: " + " ".join(sorted(TYPES))
        )
    return TYPES[tag]
