"""Where the time went, per named span, recorded in the process that spent it.

Two consumers, one recording. `--debug` puts every span in the log as it closes, which is
what a bug report needs; the registry accumulates count, total and worst-case per name,
which is what "why is this page slow" needs — a page that makes forty 40 ms calls and a
page that makes one 1.6 s call look identical in a stopwatch and are entirely different
problems.

Cheap enough to leave on: a span is two `monotonic()` reads and a dict update. It is
deliberately not conditional on the log level, because the interesting measurement is
always the one taken before anyone thought to turn measurement on.

Spans nest. `detail.host` contains `hostinfo.gather` contains `soap.host.config`, and the
report indents by the dot-depth of the name rather than by tracking a stack, so a span
opened on a worker thread and one opened on the UI thread do not have to agree about
whose child they are.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from .log import mod

log = mod("perf")


@dataclass
class Span:
    """One named measurement point, accumulated over a process."""

    name: str
    calls: int = 0
    total: float = 0.0
    worst: float = 0.0
    # Set by whoever knows: rows returned, bytes read, VMs walked. Reported as a total,
    # because "one call, 1.2 s, 4 objects" and "one call, 1.2 s, 9000 objects" are
    # different findings and the elapsed time alone cannot tell them apart.
    items: int = 0
    detail: str = ""
    children: set[str] = field(default_factory=set)

    @property
    def mean(self) -> float:
        return self.total / self.calls if self.calls else 0.0


_lock = threading.Lock()
_spans: dict[str, Span] = {}
_order: list[str] = []
# Per-thread stack of open span names, so a span can name its parent without the caller
# having to pass one down through four layers of rendering code.
_stack = threading.local()


def _current() -> list[str]:
    if not hasattr(_stack, "names"):
        _stack.names = []
    return _stack.names


@contextmanager
def span(name: str, detail: str = ""):
    """Time a block and record it under `name`.

    Yields a small handle whose `items` and `detail` the block may set once it knows what
    it actually did — the count is rarely known before the call that produces it.
    """
    handle = _Handle()
    stack = _current()
    parent = stack[-1] if stack else None
    stack.append(name)
    started = time.monotonic()
    try:
        yield handle
    finally:
        elapsed = time.monotonic() - started
        stack.pop()
        with _lock:
            entry = _spans.get(name)
            if entry is None:
                entry = _spans[name] = Span(name)
                _order.append(name)
            entry.calls += 1
            entry.total += elapsed
            entry.worst = max(entry.worst, elapsed)
            entry.items += handle.items
            if handle.detail:
                entry.detail = handle.detail
            if parent:
                _spans.setdefault(parent, Span(parent)).children.add(name)
        # DEBUG, not INFO: on a page that draws thirty blocks this is thirty lines, which
        # is the right amount for a report pasted into an issue and far too much for a
        # console someone is trying to work in.
        suffix = f" · {handle.items} items" if handle.items else ""
        suffix += f" · {handle.detail}" if handle.detail else ""
        log.debug(f"{name} {elapsed * 1000:.0f}ms{suffix}")


class _Handle:
    __slots__ = ("items", "detail")

    def __init__(self):
        self.items = 0
        self.detail = ""


def timed(name: str):
    """Decorator form, for a function whose whole body is the span."""

    def wrap(func):
        from functools import wraps

        @wraps(func)
        def inner(*args, **kwargs):
            with span(name):
                return func(*args, **kwargs)

        return inner

    return wrap


def instrument_stub(stub) -> bool:
    """Time every SOAP round trip this connection makes, at the wire.

    Spans placed in our own call sites measure only the calls our own code knows it is
    making. pyVmomi fetches properties lazily: `host.config` looks like an attribute read
    and is a full round trip that returns the entire HostConfigInfo, and no amount of
    instrumenting `Session` can see it. Both entry points are patched on the stub instance
    rather than the class, so an app holding four sessions still measures each one and
    nothing leaks into a process that only imported us.

    Returns False on a stub that has neither method — a fixture session has no wire, and a
    telemetry call that raised there would make the demo the one place that cannot be
    profiled.
    """
    if getattr(stub, "_zcli_instrumented", False):
        return True
    if not (hasattr(stub, "InvokeMethod") and hasattr(stub, "InvokeAccessor")):
        return False

    invoke_method = stub.InvokeMethod
    invoke_accessor = stub.InvokeAccessor

    def timed_method(mo, info, args, outerStub=None):  # noqa: N803 - pyVmomi's signature
        # The managed object type is in the name, not in a detail field. "80 × config"
        # says a page is slow; "80 × DistributedVirtualPortgroup.config" says which loop
        # is doing it, on a vCenter with four hosts and eighty portgroups.
        with span(f"soap.{type(mo).__name__.rsplit('.', 1)[-1]}.{info.name}"):
            return invoke_method(mo, info, args, outerStub)

    def timed_accessor(mo, info):
        # Named by what was fetched, not by the method: every lazy property read is the
        # same `Fetch` on the wire, and "31 × Fetch" answers nothing while
        # "soap.fetch:HostSystem.config" is the finding.
        with span(f"soap.fetch:{type(mo).__name__.rsplit('.', 1)[-1]}.{info.name}"):
            return invoke_accessor(mo, info)

    stub.InvokeMethod = timed_method
    stub.InvokeAccessor = timed_accessor
    stub._zcli_instrumented = True
    return True


def reset() -> None:
    """Forget everything measured so far.

    Called between the runs of a comparison, and at the start of a page open when the
    question is "what did *this* open cost" rather than "what has the session cost".
    """
    with _lock:
        _spans.clear()
        _order.clear()


def snapshot() -> list[Span]:
    """Every span so far, in the order each was first seen."""
    with _lock:
        return [_spans[name] for name in _order]


def summary() -> str:
    """One line: wall clock, round trips, and the worst single call.

    The line that belongs in a normal log. A page is slow for one of two reasons — one
    call that is slow, or many calls that are not — and the round-trip count is what tells
    them apart. The full table stays at DEBUG, because thirty rows per page open is a
    report and not a log.
    """
    rows = snapshot()
    if not rows:
        return "nothing measured"
    wire = [s for s in rows if s.name.startswith("soap.")]
    calls = sum(s.calls for s in wire)
    spent = sum(s.total for s in wire)
    worst = max(wire, key=lambda s: s.worst, default=None)
    out = f"{calls} round trips, {spent * 1000:.0f}ms on the wire"
    if worst is not None:
        out += f" · slowest {worst.name[5:]} {worst.worst * 1000:.0f}ms"
    return out


def report(sort: str = "total") -> str:
    """A table of where the time went, for a log, a terminal or an issue.

    Sorted by total by default — the sum is what a user waits for. Sorted by `worst` it
    answers a different and equally common question, which is which single call is the one
    that makes the screen appear to hang.
    """
    rows = snapshot()
    if not rows:
        return "no spans recorded"
    key = {"total": lambda s: -s.total,
           "worst": lambda s: -s.worst,
           "calls": lambda s: -s.calls,
           "order": lambda s: _order.index(s.name)}.get(sort, lambda s: -s.total)
    rows = sorted(rows, key=key)

    width = max(len(s.name) for s in rows)
    grand = max((s.total for s in rows), default=0) or 1
    out = [f"{'span':<{width}}  {'calls':>5}  {'total':>9}  {'mean':>8}  "
           f"{'worst':>8}  {'items':>7}  share"]
    out.append("-" * (width + 56))
    for s in rows:
        share = s.total / grand
        bar = "█" * round(share * 20)
        out.append(f"{s.name:<{width}}  {s.calls:>5}  {s.total * 1000:>7.0f}ms  "
                   f"{s.mean * 1000:>6.0f}ms  {s.worst * 1000:>6.0f}ms  "
                   f"{s.items or '':>7}  {bar}")
    return "\n".join(out)
