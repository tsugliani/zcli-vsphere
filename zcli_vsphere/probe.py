"""Connection probe, shared by ``env add``/``env test`` and the TUI's form.

Reported step by step because "it failed" is useless: knowing whether TCP, TLS, login,
or privileges failed is the whole difference between a fix and a guess. The privilege
check earns its extra round trip — discovering you cannot import an OVA *after*
uploading it is precisely the failure this tool exists to avoid.
"""

from __future__ import annotations

import socket
import ssl
import time
from collections.abc import Iterator
from dataclasses import dataclass

from pyVmomi import vim

from .config import Environment
from .errors import ZcliError
from .objects import plural
from .vsphere import connect

# Privileges needed for the sync and deploy workflows.
NEEDED = (
    "VirtualMachine.Provisioning.DeployTemplate",
    "VirtualMachine.Inventory.Create",
    "Resource.AssignVMToPool",
    "Datastore.AllocateSpace",
)


@dataclass
class Step:
    name: str
    ok: bool | None  # None = warning, not a failure
    text: str
    note: str = ""


def probe(env: Environment) -> Iterator[Step]:
    """Yield steps as they complete so both surfaces can stream them."""
    started = time.monotonic()
    try:
        with socket.create_connection((env.host, env.port), timeout=8):
            pass
        ms = (time.monotonic() - started) * 1000
        yield Step("tcp", True, f"{env.host}:{env.port}", f"{ms:.0f} ms")
    except OSError as exc:
        yield Step("tcp", False, f"{env.host}:{env.port}", str(exc))
        return

    if env.insecure:
        yield Step("tls", None, "verification disabled", "self-signed accepted")
    else:
        try:
            context = ssl.create_default_context()
            with (
                socket.create_connection((env.host, env.port), timeout=8) as raw,
                context.wrap_socket(raw, server_hostname=env.host) as tls,
            ):
                subject = dict(x[0] for x in tls.getpeercert()["subject"])
            yield Step("tls", True, "certificate valid", subject.get("commonName", ""))
        except Exception as exc:
            yield Step("tls", False, "certificate verify failed", str(exc))
            return

    try:
        session = connect(env)
    except ZcliError as exc:
        yield Step("login", False, exc.message, exc.detail or "")
        return

    yield Step("login", True, env.user, "session acquired")

    about = session.content.about
    # fullName already embeds the build, which would print it twice.
    yield Step("api", True, f"{about.name} {about.version}", f"build {about.build}")
    env.api_version = about.apiVersion

    counts = _scope(session)
    yield Step("scope", True, counts, "")

    granted, missing = _privileges(session)
    if missing:
        yield Step("privs", None, f"missing {len(missing)}", ", ".join(missing))
    elif granted:
        yield Step("privs", True, "provisioning privileges present", "import + clone ok")


def _scope(session) -> str:
    content = session.content
    parts = []
    for label, kind in (
        ("datacenter", vim.Datacenter),
        ("cluster", vim.ClusterComputeResource),
        ("host", vim.HostSystem),
        ("VM", vim.VirtualMachine),
    ):
        view = content.viewManager.CreateContainerView(content.rootFolder, [kind], True)
        try:
            count = len(view.view)
        finally:
            view.Destroy()
        parts.append(plural(count, label))
    return " · ".join(parts)


def _privileges(session) -> tuple[bool, list[str]]:
    """Best effort: not every deployment exposes the authorization manager, and a
    missing answer must not look like a missing privilege."""
    try:
        manager = session.content.authorizationManager
        result = manager.HasPrivilegeOnEntity(
            entity=session.content.rootFolder,
            sessionId=session.si.content.sessionManager.currentSession.key,
            privId=list(NEEDED),
        )
        missing = [name for name, ok in zip(NEEDED, result, strict=False) if not ok]
        return True, missing
    except Exception:
        return False, []
