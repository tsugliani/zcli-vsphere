"""One exception family, mapped to the documented exit codes.

Every error the operator can cause carries its own exit code so a script can tell
"not found" from "auth failed" from "partially succeeded" without parsing text.
"""

from __future__ import annotations

import re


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


def fault_text(exc: BaseException) -> str:
    """A vSphere fault as a sentence an operator can act on.

    `str()` on a pyVmomi fault prints the wire structure — eleven lines of
    `dynamicType = <unset>` around the one sentence that matters:

        stop TSM-SSH failed: (vim.fault.NoPermission) {
           dynamicType = <unset>, …

    Every `MethodFault` carries `msg`, which is vCenter's own localised sentence, and that
    is what belongs on screen. `NoPermission` gets more than that: it names the privilege
    the account is missing, which turns "denied" into something the person holding the
    ticket can ask for by name.

    Anything that is not a vSphere fault comes back as it was — this is a translator, not
    a filter, and swallowing the text of an unexpected error would be worse than an ugly
    one.
    """
    try:
        from pyVmomi import vim, vmodl
    except Exception:  # noqa: BLE001 - pyVmomi is a dependency; never fail *here*
        return str(exc)

    if isinstance(exc, vim.fault.NoPermission):
        # `privilegeId` is the single missing privilege; `missingPrivileges` is the
        # per-entity breakdown some versions send instead. Either can be empty.
        wanted = [exc.privilegeId] if getattr(exc, "privilegeId", None) else []
        for entry in (getattr(exc, "missingPrivileges", None) or []):
            wanted.extend(getattr(entry, "privilegeIds", None) or [])
        privileges = ", ".join(dict.fromkeys(p for p in wanted if p))
        if privileges:
            return f"permission denied — this account is missing {privileges}"
        return "permission denied"

    if isinstance(exc, vmodl.MethodFault):
        message = (getattr(exc, "msg", "") or "").strip()
        if message:
            return message
        # No localised message: the fault's own name, spaced out, beats the struct dump.
        name = type(exc).__name__.rsplit(".", 1)[-1]
        return re.sub(r"(?<!^)(?=[A-Z])", " ", name).lower()

    return str(exc)
