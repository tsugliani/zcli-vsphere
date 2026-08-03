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
        self.app.call_from_thread(self.notify, str(message)[:160], severity="error")
