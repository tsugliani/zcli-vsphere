"""One exception family, mapped to the documented exit codes.

Every error the operator can cause carries its own exit code so a script can tell
"not found" from "auth failed" from "partially succeeded" without parsing text.
"""

from __future__ import annotations


class ZcliError(Exception):
    """Base for anything we report cleanly instead of as a traceback.

    ``hint`` is the next command to run, printed under the message. ``detail`` holds
    the underlying fault text — usually the most useful part when vSphere refuses.
    """

    exit_code = 1
    label = "error"

    def __init__(self, message: str, *, detail: str | None = None, hint: str | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail
        self.hint = hint


class UsageError(ZcliError):
    exit_code = 2
    label = "usage"


class ConnectionFailed(ZcliError):
    exit_code = 3
    label = "connection"


class AuthFailed(ZcliError):
    exit_code = 3
    label = "login failed"


class TlsFailed(ZcliError):
    exit_code = 3
    label = "tls"


class PrivilegeError(ZcliError):
    exit_code = 3
    label = "privilege"


class NotFound(ZcliError):
    exit_code = 4
    label = "not found"

    def __init__(self, message: str, *, near: list[str] | None = None, **kw):
        super().__init__(message, **kw)
        self.near = near or []


class Ambiguous(ZcliError):
    """A bare name matched more than one object. Never guess — vSphere allows
    duplicate names across folders and datacenters, and picking the first match is
    how the wrong VM gets destroyed."""

    exit_code = 4
    label = "ambiguous"

    def __init__(self, message: str, *, candidates: list[tuple[str, str, str]], **kw):
        super().__init__(message, **kw)
        self.candidates = candidates  # (moref, path, extra)


class TaskFailed(ZcliError):
    exit_code = 5
    label = "task failed"


class Aborted(ZcliError):
    exit_code = 6
    label = "aborted"


class Partial(ZcliError):
    """Bulk operations never stop at the first failure; this reports the tally."""

    exit_code = 7
    label = "partial"
