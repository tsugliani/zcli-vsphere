"""Keep a dropped connection off the screen.

A TUI holds one connection for hours. In that time vCenter restarts a service, a load
balancer recycles an idle socket, a firewall forgets the flow — and the call in flight
fails with ``RemoteDisconnected: Remote end closed connection without response`` or a
reset, with no fault attached and nothing the operator did wrong.

Textual reports an exception raised inside a worker by replacing the screen with a
traceback. That is the right default for a bug and the wrong one for plumbing: the
operator is told about `http.client` when the honest answer is "the connection dropped and
has been remade".

So every worker that talks to vCenter runs through :func:`guarded`, which reconnects and
runs the work again once, and turns anything still failing into one line at the bottom of
the screen. Once, deliberately — a failure that survives a reconnect is a real failure,
and retrying a broken vCenter in a loop is how a TUI hangs instead of reporting.

Two things a worker has to do for that to be true, and twenty of them were not:

* **A worker that catches everything itself never lets the guard see anything.** Most panes
  put the fault in the pane rather than in a toast, which is right — but `except Exception`
  swallows the dropped socket along with the real refusals, so `@guarded` above it is
  decoration. Such a handler has to `raise` when :func:`transient` says the fault was the
  connection.
* **A worker that *changes* something must not be re-run.** A dropped socket does not say
  whether the change was applied, and repeating a relocate starts a second relocate. Those
  call :func:`remade` instead: the session is put back, the work is not repeated, and the
  operator is told what is and is not known.
"""

from __future__ import annotations

import contextlib
import functools

from ..log import mod
from ..vsphere import is_transient

log = mod("tui")


def guarded(method):
    """Wrap a worker so a dropped connection is invisible and a failure is one line.

    The screen this decorates has to have an ``app``; everything in this package does.
    """

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except Exception as first:  # noqa: BLE001 - deciding what to do with it *is* the job
            session = getattr(getattr(self, "app", None), "session", None)
            if session is not None and is_transient(first) and session.recover(first):
                log.info("connection was remade; running the same work again")
                try:
                    return method(self, *args, **kwargs)
                except Exception as second:  # noqa: BLE001
                    _report(self, second)
                    return None
            _report(self, first)
            return None

    return wrapper


def transient(exc: BaseException) -> bool:
    """Whether this fault was the connection, and so belongs to the guard.

    Re-exported here so a pane can write `if resilient.transient(exc): raise` without
    importing the vSphere layer for one predicate — and so the reason for that line has
    somewhere to be written down.
    """
    return is_transient(exc)


def remade(screen, exc: BaseException) -> str | None:
    """Put the session back without repeating the work, for a worker that changes things.

    Returns the sentence to show, or `None` when the fault was not the connection and is
    the pane's own business as usual.

    The distinction this exists for: a socket that dies between issuing a relocate and
    hearing about it looks exactly like one that dies before the call is made, and the
    difference is whether a migration is now running. `@guarded` would run the work again
    and start a second one. So the connection is remade — otherwise every later action in
    the pane fails too — and the operator is told what is unknown rather than being shown
    `RemoteDisconnected` and left to guess.
    """
    if not is_transient(exc):
        return None
    session = getattr(getattr(screen, "app", None), "session", None)
    if session is None or not session.recover(exc):
        return "the connection dropped and could not be remade"
    log.info("connection was remade; the work was not repeated")
    return ("the connection dropped while this was running — it has been remade, but "
            "vCenter may have carried on: check the task list")


def _report(self, exc: BaseException) -> None:
    """One line, in the app's own voice, and the whole thing in the log.

    A traceback belongs in the log file where it can be read after the fact, not over the
    inventory somebody was looking at.
    """
    log.exception(f"{type(exc).__name__}: {exc}")
    message = getattr(exc, "msg", None) or str(exc) or type(exc).__name__
    # A screen that has gone away cannot be told, and failing to report a failure must
    # not itself become one.
    with contextlib.suppress(Exception):
        self.app.call_from_thread(self.notify, str(message), severity="error")
