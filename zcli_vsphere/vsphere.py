"""vCenter session, the batched property collector, and the inventory path index.

The single most important rule in this codebase lives here: **no caller may read a
managed object attribute directly.** On pyvmomi every plain attribute access is a SOAP
round trip, so a list view that touches five attributes across two hundred VMs is a
thousand round trips. Everything goes through :func:`collect` instead, which fetches
exactly the declared properties in one call.
"""

from __future__ import annotations

import atexit
import contextlib
import fnmatch
import http.client
import socket
import ssl
import threading
import time
import urllib.error
from dataclasses import dataclass, field
from typing import Any

from pyVim.connect import Disconnect, SmartConnect
from pyVmomi import vim, vmodl

from . import telemetry
from .config import Environment
from .errors import AuthFailed, ConnectionFailed, TaskFailed, TlsFailed
from .log import mod, register_secret

log = mod("vsphere")

# Folders vSphere creates under every datacenter. Their names are the first segment of
# every inventory path, and they are exactly the explorer's four hierarchies.

# What a dropped connection looks like from here. pyVmomi surfaces the session expiring
# as a fault and the socket dying as whatever the transport raised, so recovery has to
# recognise both — and a stack trace containing `RemoteDisconnected` is the tool telling
# an operator about its own plumbing.
# Sessions already logged out, by id. `atexit` holds a reference to every one it was
# registered with, so an id here cannot be reused by something else while it matters.
_CLOSED: set[int] = set()

TRANSIENT = (
    http.client.RemoteDisconnected,
    http.client.BadStatusLine,
    http.client.IncompleteRead,
    ConnectionResetError,
    ConnectionAbortedError,
    BrokenPipeError,
    socket.timeout,
    ssl.SSLEOFError,
    ssl.SSLZeroReturnError,
)


def is_transient(exc: BaseException) -> bool:
    """Whether this failure is the connection rather than the request.

    An expired session counts, because taking it back is exactly what recovery does. Any
    other fault does not, and the check for that comes first: a fault means vCenter
    answered, so the connection is alive and the refusal is real.

    That ordering is not fussiness. Python links an exception raised inside an ``except``
    block to the one being handled, so a wrong password raised while recovering from an
    expired session carries the expired session in its context — and a chain walk that
    does not stop at the fault first will retry a bad credential forever.
    """
    if isinstance(exc, vim.fault.NotAuthenticated):
        return True
    if isinstance(exc, vmodl.MethodFault):
        return False

    # Below the fault layer: pyVmomi surfaces a dead socket as whatever the transport
    # raised, sometimes wrapped, so the chain is walked — bounded, since a cycle in
    # __context__ is possible and an infinite loop here would hang the reconnect.
    seen = 0
    while exc is not None and seen < 8:
        if isinstance(exc, TRANSIENT):
            return True
        # `urlopen error [Errno 54] Connection reset by peer` arrives as URLError with the
        # real cause inside, and vCenter behind a proxy produces a plain OSError.
        if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, OSError):
            return True
        if isinstance(exc, OSError) and exc.errno in (54, 32, 104, 110, 60):
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False


def moid(obj) -> str:
    """``vm-1042``. Stable for the life of the object and what scripts should store."""
    return obj._moId


def env_of(session) -> str:
    """The name a session answers to, for keying anything that is per-vCenter.

    Beside :func:`moid` because the two are one identity: a moref names an object inside
    one vCenter and something else in the next, so anything held across several — a tree's
    open branches, which objects have a task on them, which template is transferring — has
    to say which estate it means. One function rather than the same `getattr` chain at each
    call site, because two spellings of "which vCenter is this" is how a lookup comes to
    miss.
    """
    return getattr(getattr(session, "env", None), "name", "") or "?"


@dataclass
class Session:
    """A live connection plus the caches that keep it fast."""

    env: Environment
    si: Any
    content: Any
    _paths: dict[str, str] = field(default_factory=dict)
    _names: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    _rows: dict[str, list[dict]] = field(default_factory=dict)
    # Container views, kept for the session. Every `collect` used to spend three round
    # trips where one carried the answer: CreateContainerView, RetrievePropertiesEx,
    # Destroy — measured against the lab, 69 of `find`'s 73 round trips were that trio.
    # A view is cheap for vCenter to keep and tracks membership by itself, so it is
    # created once per (root, type, recursive) and lives as long as the login does.
    # Cleared on relogin: `Login` opens a new server-side session and the old session's
    # views die with it.
    _views: dict[tuple, Any] = field(default_factory=dict)
    _view_lock: Any = field(default_factory=threading.Lock)
    # There is a real SOAP endpoint here, so WaitForUpdatesEx is available.
    supports_updates: bool = True
    _keepalive: Any = None
    reconnects: int = 0

    # ── staying logged in ────────────────────────────────────────────────────
    def relogin(self) -> None:
        """Log back in on the *same* stub.

        Not a fresh SmartConnect: that would hand back a new connection, and every managed
        object already handed out — the ``obj`` on every cached row, the one a detail page
        is holding — stays bound to the old one and keeps failing. Logging in on the stub
        the objects already reference revives all of them, which was verified against the
        lab by logging out and reading an object fetched beforehand.
        """
        self.content.sessionManager.Login(self.env.user, self.env.password, None)
        with self._view_lock:
            self._views.clear()
        self.reconnects += 1
        log.info(f"session re-established on {self.env.host} (reconnect {self.reconnects})")

    def recover(self, exc: BaseException) -> bool:
        """True if this failure was the connection, and we have a working one again.

        Two different deaths look alike from a caller's point of view. The session can
        expire — vCenter says so with ``NotAuthenticated`` — and the socket underneath it
        can be closed by vCenter, a load balancer or a NAT table with a shorter idea of
        idle than ours, which arrives as ``RemoteDisconnected`` or a reset connection with
        no fault attached at all. Both are recoverable and neither is the operator's
        business; anything else is the caller's problem, because a permission error must
        not be retried into a loop and a wrong password must surface rather than be
        swallowed.
        """
        if not is_transient(exc):
            return False
        try:
            self.relogin()
        except Exception as relogin_failed:  # noqa: BLE001
            # The first attempt after a dropped socket often fails on the same dead
            # connection; pyVmomi opens a new one for the next call, so one more try is
            # worth it before giving up on a connection the operator cannot see.
            if not is_transient(relogin_failed):
                log.warning(f"could not re-establish the session: {relogin_failed}")
                return False
            try:
                self.relogin()
            except Exception as second_failure:  # noqa: BLE001
                log.warning(f"could not re-establish the session: {second_failure}")
                return False
        return True

    def retrying(self, call):
        """Run a call, and run it again if the connection died underneath it.

        Once, not in a loop: a failure that survives a reconnect is a real failure, and a
        retry loop over a broken vCenter is how a TUI hangs instead of reporting.
        """
        with telemetry.span("soap.call"):
            try:
                return call()
            except Exception as exc:  # noqa: BLE001 - narrowed by is_transient
                if not is_transient(exc) or not self.recover(exc):
                    raise
                return call()

    def keep_alive(self, every: float = 600.0) -> None:
        """Ping vCenter often enough that an idle session never times out.

        vCenter closes an idle session after 30 minutes by default, which is how a TUI left
        open over lunch comes back to `The session is not authenticated`. One CurrentTime
        call every ten minutes costs nothing and means the failure does not happen, rather
        than being recovered from once it has.
        """
        import threading

        if self._keepalive is not None:
            return

        def ping() -> None:
            while True:
                time.sleep(every)
                try:
                    self.si.CurrentTime()
                except vim.fault.NotAuthenticated:
                    # Killed server-side rather than idled out; take it back now so the
                    # next thing the operator does is not the thing that discovers it.
                    with contextlib.suppress(Exception):
                        self.relogin()
                except Exception as exc:  # noqa: BLE001 - a lost network is not fatal here
                    log.debug(f"keepalive: {exc}")

        self._keepalive = threading.Thread(target=ping, daemon=True, name="zcli-keepalive")
        self._keepalive.start()

    # ── properties ───────────────────────────────────────────────────────────
    def collect_for(self, objs: list, props: tuple[str, ...] | list[str]) -> dict[str, dict]:
        """One batched read of ``props`` for a *specific* list of managed objects.

        The container-view version answers "every VM in the vCenter"; this one answers
        "these fifty-two VMs", which is what a detail page actually needs. Touching them
        one at a time costs a round trip each — measured at 38 ms per VM against a
        production vCenter, so 2 s of frozen UI for one datastore page, against 0.2 s here.
        """
        if not objs:
            return {}

        # The same rule `rows_for` follows, for the same thread and the same reason: a
        # detail page's first paint runs on the UI thread and must not wait on a round
        # trip. Guarding only the listings left this open — the datastore page asks every
        # VM on the store for its `layoutEx` here, and did it on the first paint.
        from . import inventory

        if inventory.only_cached():
            return {}

        # A caller holding a page's cached object must not have to know it is holding one.
        objs = [unwrap(obj) for obj in objs]
        prop_specs: dict[type, vmodl.query.PropertyCollector.PropertySpec] = {}
        for obj in objs:
            prop_specs.setdefault(
                type(obj),
                vmodl.query.PropertyCollector.PropertySpec(
                    type=type(obj), all=False, pathSet=list(props)
                ),
            )
        filter_spec = vmodl.query.PropertyCollector.FilterSpec(
            objectSet=[
                vmodl.query.PropertyCollector.ObjectSpec(obj=obj, skip=False) for obj in objs
            ],
            propSet=list(prop_specs.values()),
        )

        kinds = ", ".join(sorted(kind.__name__ for kind in prop_specs))
        log.trace(f"scoped {kinds} objs={len(objs)}")
        log.trace(f"props {kinds} ({len(props)}): {', '.join(props)}")

        out: dict[str, dict] = {}
        options = vmodl.query.PropertyCollector.RetrieveOptions()
        try:
            result = self.retrying(
                lambda: self.content.propertyCollector.RetrievePropertiesEx(
                    [filter_spec], options
                )
            )
            while result is not None:
                for obj_content in result.objects:
                    row = {"obj": obj_content.obj, "moref": moid(obj_content.obj)}
                    for prop in obj_content.propSet or ():
                        row[prop.name] = prop.val
                    out[row["moref"]] = row
                if not result.token:
                    break
                result = self.content.propertyCollector.ContinueRetrievePropertiesEx(result.token)
        except vmodl.MethodFault as exc:
            # A detail pane is worth showing without its extras.
            log.warning(f"scoped collect failed: {getattr(exc, 'msg', exc)}")
        return out

    def collect(
        self,
        vim_type: type,
        props: tuple[str, ...] | list[str],
        *,
        root=None,
        recursive: bool = True,
    ) -> list[dict]:
        """One batched RetrievePropertiesEx for every object of ``vim_type``.

        Returns dicts of the requested property paths, plus ``obj`` and ``moref``.
        Missing properties are simply absent — vSphere omits unset ones rather than
        returning null, and a powered-off VM legitimately has no ``guest.ipAddress``.
        """
        # TRACE carries the *arguments*, not just the timing. `soap.RetrievePropertiesEx
        # 26ms` says a call was slow and nothing about why; the property paths are what
        # decides whether it was slow because it asked for something expensive, and they
        # are the first thing anybody optimising a listing needs. Behind `-vv` because a
        # thirty-one path list on every call is noise while you are reading anything else.
        log.trace(f"view {vim_type.__name__} root={moid(root) if root else 'rootFolder'} "
                  f"recursive={recursive}")
        log.trace(f"props {vim_type.__name__} ({len(props)}): {', '.join(props)}")

        def read(view) -> list[dict]:
            traversal = vmodl.query.PropertyCollector.TraversalSpec(
                name="view", path="view", skip=False, type=vim.view.ContainerView
            )
            obj_spec = vmodl.query.PropertyCollector.ObjectSpec(
                obj=view, skip=True, selectSet=[traversal]
            )
            prop_spec = vmodl.query.PropertyCollector.PropertySpec(
                type=vim_type, all=False, pathSet=list(props)
            )
            filter_spec = vmodl.query.PropertyCollector.FilterSpec(
                objectSet=[obj_spec], propSet=[prop_spec]
            )
            options = vmodl.query.PropertyCollector.RetrieveOptions()

            rows: list[dict] = []
            result = self.content.propertyCollector.RetrievePropertiesEx([filter_spec], options)
            while result is not None:
                for obj_content in result.objects:
                    row = {"obj": obj_content.obj, "moref": moid(obj_content.obj)}
                    for prop in obj_content.propSet or ():
                        row[prop.name] = prop.val
                    rows.append(row)
                if not result.token:
                    break
                log.trace(f"continue {vim_type.__name__} · {len(rows)} rows so far")
                result = self.content.propertyCollector.ContinueRetrievePropertiesEx(
                    result.token
                )
            return rows

        try:
            try:
                rows = read(self._view_for(root, vim_type, recursive))
            except vmodl.fault.ManagedObjectNotFound:
                # The kept view died — vCenter recycled the session underneath us and
                # `relogin` has not run yet, or an operator's logout reaped it. One fresh
                # view, one more try; a failure that survives that is a real failure.
                rows = read(self._view_for(root, vim_type, recursive, renew=True))
        except vmodl.query.InvalidProperty as exc:
            # A property path valid on one API version can be rejected on another.
            # Name the path: "invalid property" alone sends you hunting.
            raise TaskFailed(
                f"{vim_type.__name__} does not support property {exc.name}",
                detail=f"requested: {', '.join(props)}",
                hint="this is a bug in zcli-vsphere, please report the vCenter version",
            ) from exc
        except vmodl.MethodFault as exc:
            raise TaskFailed(
                f"collecting {vim_type.__name__} failed",
                detail=getattr(exc, "msg", str(exc)),
            ) from exc
        log.debug(f"collect {vim_type.__name__} props={len(props)} rows={len(rows)}")
        return rows

    def _view_for(self, root, vim_type: type, recursive: bool, *, renew: bool = False):
        """The container view for this scope, created once and kept for the session.

        The trio this retires — create, retrieve, destroy, per call — was 69 of `find`'s
        73 round trips against the lab. A view tracks its container's membership on the
        server, so reusing one returns today's objects, not the creation day's; what it
        cannot survive is its session, which is why `relogin` clears the cache and
        `renew` exists for the one caller that finds a corpse before `relogin` ran.
        """
        return self._multi_view_for(root, (vim_type,), recursive, renew=renew)

    def _multi_view_for(self, root, vim_types: tuple[type, ...], recursive: bool,
                        *, renew: bool = False):
        key = (moid(root) if root is not None else "",
               tuple(t.__name__ for t in vim_types), recursive)
        with self._view_lock:
            if renew:
                self._views.pop(key, None)
            view = self._views.get(key)
            if view is None:
                view = self.retrying(
                    lambda: self.content.viewManager.CreateContainerView(
                        root or self.content.rootFolder, list(vim_types), recursive
                    )
                )
                self._views[key] = view
        return view

    def collect_many(
        self, wants: list[tuple[type, tuple[str, ...]]]
    ) -> dict[tuple[type, tuple[str, ...]], list[dict]]:
        """Several types' worth of `collect`, in one round trip.

        `prime` used to overlap nine collector calls on a thread pool because they had
        nothing to say to each other — but the collector itself takes several property
        specs against one multi-type view, so the honest fix is not nine overlapped
        calls, it is one call. One view over the union of types (kept for the session
        like every other view), one `RetrievePropertiesEx` with a spec per type, and the
        rows dealt back out by which want's type each object answers to.

        Wants whose types collide (one a subclass of another, or the same type twice
        with different properties) fall back to plain `collect`, because the collector
        would answer with the union of their properties and nothing here could deal a
        row's keys back apart.
        """
        if not wants:
            return {}
        batched: list[tuple[type, tuple[str, ...]]] = []
        aside: list[tuple[type, tuple[str, ...]]] = []
        for want in wants:
            claimed = [b for b in batched
                       if issubclass(want[0], b[0]) or issubclass(b[0], want[0])]
            (aside if claimed else batched).append(want)

        out: dict[tuple[type, tuple[str, ...]], list[dict]] = {}
        for want in aside:
            out[want] = self.collect(want[0], want[1])
        if not batched:
            return out
        if len(batched) == 1:
            out[batched[0]] = self.collect(batched[0][0], batched[0][1])
            return out

        types = tuple(sorted((w[0] for w in batched), key=lambda t: t.__name__))
        log.trace(f"collect_many: {', '.join(t.__name__ for t in types)}")

        def read(view) -> dict:
            traversal = vmodl.query.PropertyCollector.TraversalSpec(
                name="view", path="view", skip=False, type=vim.view.ContainerView
            )
            obj_spec = vmodl.query.PropertyCollector.ObjectSpec(
                obj=view, skip=True, selectSet=[traversal]
            )
            filter_spec = vmodl.query.PropertyCollector.FilterSpec(
                objectSet=[obj_spec],
                propSet=[vmodl.query.PropertyCollector.PropertySpec(
                    type=want_type, all=False, pathSet=list(props))
                    for want_type, props in batched],
            )
            options = vmodl.query.PropertyCollector.RetrieveOptions()

            dealt: dict = {want: [] for want in batched}
            result = self.content.propertyCollector.RetrievePropertiesEx(
                [filter_spec], options)
            while result is not None:
                for obj_content in result.objects:
                    # The most specific want the object answers to: a StoragePod is a
                    # Folder as well, and belongs to whoever asked more precisely.
                    owners = [w for w in batched if isinstance(obj_content.obj, w[0])]
                    if not owners:
                        continue
                    owner = max(owners, key=lambda w: len(w[0].__mro__))
                    row = {"obj": obj_content.obj, "moref": moid(obj_content.obj)}
                    for prop in obj_content.propSet or ():
                        row[prop.name] = prop.val
                    dealt[owner].append(row)
                if not result.token:
                    break
                result = self.content.propertyCollector.ContinueRetrievePropertiesEx(
                    result.token)
            return dealt

        try:
            try:
                dealt = read(self._multi_view_for(None, types, True))
            except vmodl.fault.ManagedObjectNotFound:
                dealt = read(self._multi_view_for(None, types, True, renew=True))
        except vmodl.MethodFault as exc:
            raise TaskFailed(
                "collecting the inventory failed",
                detail=getattr(exc, "msg", str(exc)),
            ) from exc
        for want, rows in dealt.items():
            log.debug(f"collect_many {want[0].__name__} props={len(want[1])} "
                      f"rows={len(rows)}")
        out.update(dealt)
        return out

    def prefetch(self, obj, props: tuple[str, ...] = ()):
        """A managed object that reads each property once, seeded in a single call.

        pyVmomi has no property cache. `vm.config` is a round trip, and the *next*
        `vm.config` is another one — which is how one VM page came to fetch
        `VirtualMachine.config` eight separate times for a single render, at ~40 ms each,
        serially, while the pane was blank.

        Two effects, and the first is the one that matters. Every repeated read of the
        same property collapses to one, with no call site changing: the renderers still
        write `vm.config.hardware.device` and mean it. Then `props` seeds the cache from
        one batched `collect_for`, so even the first reads cost a single round trip
        between them.

        Deliberately per-build and discarded after: this app does not refresh behind the
        reader's back, and a page built from one consistent read of the object is more
        honest than one assembled from thirty reads taken seconds apart.
        """
        seed: dict = {}
        if obj is not None and props:
            try:
                fetched = self.collect_for([obj], props)
                row = fetched.get(moid(obj), {})
                for prop in props:
                    # Only whole top-level properties can seed the cache: `config` seeds
                    # it, `config.hardware.device` does not, because the attribute the
                    # renderer reads is `config`. Paths are still worth requesting — they
                    # tell the collector to send less than the whole object.
                    if prop in row:
                        seed[prop] = row[prop]
            except Exception as exc:  # noqa: BLE001 - a page must not fail on an optimisation
                log.debug(f"prefetch on {type(obj).__name__} fell back to lazy reads: {exc}")
        return Cached(obj, seed) if obj is not None else None

    def cached(self, tag: str, builder=None) -> list[dict]:  # noqa: D205
        """Per-session cache. Nothing is refreshed behind the user's back: a table that
        silently reorders while being read is worse than a stale one."""
        if tag not in self._rows:
            if builder is None:
                # A caller that will not wait: the detail page's first paint asks for what
                # is already in hand and takes nothing as an answer rather than going to
                # the vCenter on the UI thread.
                return []
            self._rows[tag] = builder()
        return self._rows[tag]

    def invalidate(self, tag: str | None = None) -> None:
        if tag is None:
            self._rows.clear()
        else:
            self._rows.pop(tag, None)
        # The path index is built from the whole inventory, so anything that changed the
        # inventory has invalidated it too. Leaving it made a freshly deployed VM show an
        # empty path everywhere — it was created after the index was built, so nothing knew
        # where it lived. Rebuilt lazily on the next lookup, in two batched calls.
        self._paths.clear()
        self._names.clear()

    # ── inventory paths ──────────────────────────────────────────────────────
    def _index_paths(self) -> None:
        """Build every object's inventory path with two batched calls.

        Walking ``obj.parent`` per object would be one round trip per ancestor per
        object. Instead fetch (name, parent) for all managed entities at once and
        resolve the chains locally.
        """
        if self._names:
            return
        rows = self.collect(vim.ManagedEntity, ("name", "parent"))
        self._names = {r["moref"]: (r.get("name", "?"), _parent_moid(r.get("parent"))) for r in rows}
        root = moid(self.content.rootFolder)
        self._adopt_vapp_members(root)
        for ref in self._names:
            self._paths[ref] = self._build_path(ref, root)

    def _adopt_vapp_members(self, root: str = "") -> None:
        """Give a vApp's VMs their parent back.

        A VM inside a vApp reports **no** `parent` at all — vCenter puts the vApp in
        `parentVApp` instead — so the walk below stopped at the first step and every one of
        them came out as `/its-own-name`. Reported off `ls` and `--json`, where a path that
        is not a path is worse than no path: it looks usable and resolves to nothing.

        One extra batched read, over virtual machines only, and only for the ones with no
        parent — which outside a vApp is none of them.
        """
        # The root folder is legitimately parentless and is not evidence of anything.
        orphans = [ref for ref, (_name, parent) in self._names.items()
                   if parent is None and ref != root]
        if not orphans:
            return
        try:
            found = self.collect(vim.VirtualMachine, ("parentVApp",))
        except Exception:  # noqa: BLE001 - paths without it are what we already had
            return
        for row in found:
            ref = row.get("moref")
            owner = _parent_moid(row.get("parentVApp"))
            if ref in self._names and owner and self._names[ref][1] is None:
                self._names[ref] = (self._names[ref][0], owner)

    def _build_path(self, ref: str, root: str) -> str:
        segments: list[str] = []
        seen: set[str] = set()
        cursor: str | None = ref
        # The root folder ("Datacenters") is not part of a path, and the guard on `seen`
        # is cheap insurance against a cycle in a broken inventory.
        while cursor and cursor != root and cursor not in seen:
            seen.add(cursor)
            name, parent = self._names.get(cursor, (None, None))
            if name is None:
                break
            segments.append(name)
            cursor = parent
        return "/" + "/".join(reversed(segments))

    def path(self, ref: str) -> str:
        self._index_paths()
        return self._paths.get(ref, "")

    def paths(self) -> dict[str, str]:
        self._index_paths()
        return self._paths

    def by_path(self, wanted: str) -> list[str]:
        """Morefs whose path matches, with glob support. A glob is scoped to the folder
        you named, which is why it is safer than a name filter for destructive work."""
        self._index_paths()
        wanted = wanted.rstrip("/")
        if any(ch in wanted for ch in "*?["):
            return [ref for ref, p in self._paths.items() if fnmatch.fnmatchcase(p, wanted)]
        return [ref for ref, p in self._paths.items() if p == wanted]

    def children(self, ref: str) -> list[str]:
        """Direct children of a container, for the explorer tree."""
        self._index_paths()
        return [r for r, (_, parent) in self._names.items() if parent == ref]

    def datacenter_name(self) -> str:
        if self.env.datacenter:
            return self.env.datacenter
        rows = self.collect(vim.Datacenter, ("name",))
        return rows[0].get("name", "") if rows else ""


def _parent_moid(parent) -> str | None:
    return moid(parent) if parent is not None else None


def connect(env: Environment) -> Session:
    """Open a session. Failure modes are separated because the fix differs: a TLS
    complaint means --insecure, a login complaint means env edit."""
    # A sealed token is not a password, and SmartConnect would try it as one and report
    # "incorrect user name or password" — which sends somebody to check a password that was
    # right all along. Refuse it by name instead: the caller skipped `config.resolve_env` or
    # `config.unsealed`, which is where the passphrase layer comes off.
    if env.password.startswith("zcli-enc:"):
        from .errors import UsageError

        raise UsageError(
            f"{env.name}'s stored password is still sealed under the passphrase",
            detail="the environment was handed to connect() without being unsealed first",
            hint="set ZCLI_VSPHERE_PASSPHRASE, or connect from the command line once",
        )
    register_secret(env.password)
    context = ssl._create_unverified_context() if env.insecure else ssl.create_default_context()

    log.info(f"connect {env.name} {env.host}:{env.port} verify={'off' if env.insecure else 'on'}")
    try:
        si = SmartConnect(
            host=env.host,
            user=env.user,
            pwd=env.password,
            port=env.port,
            sslContext=context,
        )
    except vim.fault.InvalidLogin as exc:
        raise AuthFailed(
            f"{env.user} on {env.host}:{env.port}",
            detail=getattr(exc, "msg", str(exc)),
            hint=f"zcli-vsphere env edit {env.name}",
        ) from exc
    except vim.fault.NoPermission as exc:
        raise AuthFailed(
            f"{env.user} has no permission on {env.host}",
            detail=getattr(exc, "msg", str(exc)),
        ) from exc
    except ssl.SSLError as exc:
        raise TlsFailed(
            str(exc),
            detail="this environment has TLS verification on",
            hint=f"zcli-vsphere env edit {env.name} --insecure",
        ) from exc
    except Exception as exc:  # socket errors, DNS, timeouts, vim.fault.HostConnectFault
        text = str(exc)
        if "certificate verify failed" in text or "SSL" in text:
            raise TlsFailed(
                text,
                detail="this environment has TLS verification on",
                hint=f"zcli-vsphere env edit {env.name} --insecure",
            ) from exc
        raise ConnectionFailed(f"{env.host}:{env.port}", detail=text) from exc

    atexit.register(_disconnect, si)
    # Before the first call, so the report accounts for the whole session rather than for
    # whatever happened after somebody remembered to ask.
    telemetry.instrument_stub(si._stub)
    content = si.RetrieveContent()
    about = content.about
    log.info(f"session {about.fullName} api {about.apiVersion} build {about.build}")
    session = Session(env=env, si=si, content=content)
    _load_declared(session)
    return session


def _load_declared(session) -> None:
    """Load this vCenter's declared protected list into the guard, keyed by its
    `instanceUuid` — so a moref the operator added is refused whenever this vCenter is the
    one connected, whatever alias reached it. Read-only; the label and the entries are
    written by `protected add`/`rm`. Degrades to recognised-only if the config cannot be
    read. See AGENTS.md §8b."""
    from . import config, ops

    try:
        uuid = getattr(getattr(session.content, "about", None), "instanceUuid", "") or ""
        entries = config.load().protected.get(uuid, []) if uuid else []
        ops.set_declared({entry.moref: entry for entry in entries})
    except Exception as exc:  # noqa: BLE001 - the guard degrades to recognised-only
        ops.set_declared({})
        log.warning(f"could not load the protected list: {exc!r}")


def unwrap(obj):
    """The real managed object behind a `Cached`, or whatever was passed.

    A cache is fine to *read* through and must never be *sent*: pyVmomi type-checks the
    arguments of every call it serialises, so handing one to `QueryPerf` fails with
    `expected type ManagedObject, but got Cached` — at runtime, on whichever page happens
    to ask for a counter. Anything that puts an object into a request unwraps at the point
    of the call, rather than trusting every caller to remember which of the two it holds.
    """
    return object.__getattribute__(obj, "_obj") if isinstance(obj, Cached) else obj


class Cached:
    """A managed object wrapper that fetches each property at most once.

    Only the read path. Methods pass straight through and are never cached — an operation
    is not a property, and a cached `PowerOn` would be a genuinely alarming object.
    """

    __slots__ = ("_obj", "_seen")

    def __init__(self, obj, seed: dict | None = None):
        object.__setattr__(self, "_obj", obj)
        object.__setattr__(self, "_seen", dict(seed or {}))

    def __getattr__(self, name: str):
        if name.startswith("_"):
            return getattr(object.__getattribute__(self, "_obj"), name)
        seen = object.__getattribute__(self, "_seen")
        if name in seen:
            return seen[name]
        # The round trip nobody asked for. `PREFETCH` seeds the properties a page is known
        # to want; anything else is fetched here, one at a time, on whatever thread the
        # renderer is on — which is the shape of every "why is this page slow" so far. At
        # TRACE it says which property and on what, so the answer is "add it to PREFETCH"
        # rather than a bisect.
        obj = object.__getattribute__(self, "_obj")
        log.trace(f"lazy {type(obj).__name__}.{name} — not in the prefetch")
        value = getattr(obj, name)
        if not callable(value):
            seen[name] = value
        return value

    def __repr__(self) -> str:
        return f"Cached({object.__getattribute__(self, '_obj')!r})"


def _disconnect(si) -> None:
    # Once only. `Disconnect` reads `si.content`, which is a *call* — so against a session
    # that has already been logged out, the reconnect wrapper answers the resulting
    # `NotAuthenticated` by logging back in, and the second teardown opens a session in
    # order to close it. Two round trips, after the run had finished.
    if id(si) in _CLOSED:
        return
    _CLOSED.add(id(si))
    # A torn-down session is not worth a traceback at interpreter exit.
    with contextlib.suppress(Exception):
        Disconnect(si)


def close(session) -> None:
    """Log one session out now, rather than whenever the interpreter gets to it.

    The `atexit` backstop was the only teardown, which put the two `Logout` round trips
    after everything else a run prints — including the line saying how long the run took,
    which was therefore a measurement of a run that had not finished. Closing deliberately
    makes shutdown ordered rather than incidental: the wire goes quiet, the total is
    written, the process ends.

    Takes a `Session` or a raw service instance, because both are what callers hold.

    A `Session` logs out through the content it already holds. pyVim's `Disconnect`
    re-asks the vCenter for its content in order to find the session manager — one
    `RetrieveContent` round trip on every teardown, spent fetching a pointer this
    process has held since connect — so the goodbye is said directly and `Disconnect`
    stays the path for a raw service instance, which is the caller that truly has
    nothing in hand.
    """
    si = getattr(session, "si", session)
    content = getattr(session, "content", None)
    if content is None:
        _disconnect(si)
        return
    if id(si) in _CLOSED:
        return
    _CLOSED.add(id(si))
    # A session that issued a VMRC clone ticket is not logged out: the ticket
    # authenticates by cloning it, so `Logout` here is what turned every printed
    # `vmrc://` link into a credentials prompt. vCenter's idle timeout reaps the session
    # instead. Added to `_CLOSED` above regardless, so the `atexit` backstop does not
    # log it out either.
    if getattr(session, "holds_live_ticket", False):
        log.info(f"{session.env.name}: session left open — a console ticket clones it")
        return
    with contextlib.suppress(Exception):
        content.sessionManager.Logout()
