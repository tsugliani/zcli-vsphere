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


class Protected(UsageError):
    """A guardrail refusal on a protected object. Renders as the shield panel
    (`zcli_shield`, see design/cli.md §zcli_shield), not the flat error line — the guard is a
    different, louder class than a runtime fault. A `UsageError` so exit `2` and every
    `raises(UsageError)` caller hold; `print_error` renders the panel by its own type."""

    exit_code = 2
    label = "protected"

    def __init__(self, name: str, *, verb: str, reason: str, moref: str = "",
                 env: str = "", lift: str | None = None, guidance: str | None = None, **kw):
        super().__init__(f"{name} is protected — {reason}", **kw)
        self.name = name
        self.verb = verb
        self.reason = reason   # "Object was protected on 2026-09-22" | "this session's vCenter" | ...
        self.moref = moref
        self.env = env
        self.lift = lift       # declared: the `protected rm` command to lift it
        self.guidance = guidance  # recognised: where to do it instead (no lift possible)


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


def _localised(exc: BaseException) -> str:
    """The reason out of a fault's `faultMessage`, tidied.

    vCenter wraps what the host said in "Operation failed, diagnostics report: " and
    finishes with a VSI node reference that means something to VMware support and nothing
    to anybody else. The sentence between the two is the answer.
    """
    parts: list[str] = []
    for entry in (getattr(exc, "faultMessage", None) or []):
        text = (getattr(entry, "message", "") or "").strip()
        if not text:
            continue
        text = re.sub(r"^Operation failed, diagnostics report:\s*", "", text)
        text = re.sub(r"\s*:?\s*VSI node \([^)]*\)\s*$", "", text).strip()
        if text and text not in parts:
            parts.append(text)
    return " · ".join(parts)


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
        # ESXi's own reason, when there is one. `PlatformConfigFault` — what a failed NFS
        # mount comes back as — has a `msg` of "An error occurred during host
        # configuration: ." with an empty slot where the reason should be, and puts the
        # reason in `faultMessage` instead: *the NFS server denied the mount request*,
        # which is the difference between a screenshot somebody can act on and one they
        # forward to VMware.
        detail = _localised(exc)
        if detail:
            # The template with nothing in it is worse than nothing; a real sentence keeps
            # its place and the reason follows it.
            if not message or message.rstrip().endswith((": .", ":.")):
                return detail
            return f"{message} {detail}" if detail not in message else message
        if message:
            return message
        # No localised message: the fault's own name, spaced out, beats the struct dump.
        name = type(exc).__name__.rsplit(".", 1)[-1]
        return re.sub(r"(?<!^)(?=[A-Z])", " ", name).lower()

    return str(exc)
