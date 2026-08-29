"""Storage policies (SPBM) for the files on a datastore.

The datastore browser answers what a *file* is — its size, its type, when it changed — and
says nothing about the storage policy behind it. On vSAN that policy is the whole point: two
disks in one VM's folder can be mirrored and un-mirrored, and the browser shows them
identically. The policy lives in SPBM, a separate service, keyed by the VM and the disk
rather than by the path — so this joins the two: it reads every VM's disks and homes on the
datastore, asks SPBM for their policies in one call, and hands back a map the listing can
look each file up in.

PBM is its own endpoint (`/pbm/sdk`) that reuses the vCenter session, so the connection is a
side channel off the one already open. It is best-effort: a vCenter without SPBM, an account
without the privilege, or any fault leaves the map empty and the column simply absent,
rather than failing a listing that was answered fine.
"""

from __future__ import annotations

import ssl
import threading

from .log import mod

log = mod("policies")
_lock = threading.Lock()


def _pbm(session):
    """A cached PBM profile manager for this session, or ``None`` if it cannot be reached."""
    cached = getattr(session, "_pbm_pm", "unset")
    if cached != "unset":
        return cached
    with _lock:
        if getattr(session, "_pbm_pm", "unset") != "unset":
            return session._pbm_pm
        pm = None
        try:
            import pyVmomi.SoapAdapter as soap
            from pyVmomi import VmomiSupport, pbm

            token = session.si._stub.cookie.split('"')[1]
            VmomiSupport.GetRequestContext()["vcSessionCookie"] = token
            context = ssl._create_unverified_context() if session.env.insecure \
                else ssl.create_default_context()
            stub = soap.SoapStubAdapter(host=session.env.host, port=session.env.port,
                                        version="pbm.version.version11", path="/pbm/sdk",
                                        sslContext=context)
            content = pbm.ServiceInstance("ServiceInstance", stub).PbmRetrieveServiceContent()
            pm = content.profileManager
        except Exception as exc:  # noqa: BLE001 - the column is a bonus, never a blocker
            log.debug(f"storage policies unavailable: {exc}")
            pm = None
        session._pbm_pm = pm
        return pm


def _policy_names(pm) -> dict[str, str]:
    """`{profile id: name}` for every requirement (storage) policy on this vCenter."""
    from pyVmomi import pbm

    rt = pbm.profile.ResourceType(resourceType=pbm.profile.ResourceTypeEnum.STORAGE)
    ids = pm.PbmQueryProfile(resourceType=rt, profileCategory="REQUIREMENT")
    profiles = pm.PbmRetrieveContent(profileIds=ids) if ids else []
    return {p.profileId.uniqueId: p.name for p in profiles}


def _home_dir(vm_path: str) -> str:
    """The object-UUID directory a VM's home sits in, from its `vmPathName`.

    `[store] 851e.../vm.vmx` → `851e...`. That UUID is the name the datastore browser gives
    the folder at the datastore root, so it is what a folder row is looked up by.
    """
    tail = vm_path.split("]", 1)[-1].strip()
    return tail.split("/", 1)[0] if "/" in tail else ""


def for_datastore(session, datastore, name: str) -> dict[str, str]:
    """`{key: policy name}` for every VM disk and home on the datastore.

    Keyed three ways so a listing can match a row however the browser named it: by the
    disk's own datastore path (UUID directory), by its bare file name — the form that
    survives when the folder is shown by its friendly name — and, for a home, by the folder
    UUID. Empty when SPBM cannot be reached, which is not an error.
    """
    pm = _pbm(session)
    if pm is None:
        return {}
    try:
        from pyVmomi import pbm, vim

        vms = list(getattr(datastore, "vm", None) or [])
        if not vms:
            return {}
        vc = session.content.about.instanceUuid
        info = session.collect_for(
            vms, ("config.hardware.device", "config.files.vmPathName"))

        refs: list = []
        disk_meta: dict[str, tuple[str, str]] = {}   # "moref:key" -> (path, basename)
        home_meta: dict[str, str] = {}               # moref -> home uuid dir
        for vm in vms:
            data = info.get(vm._moId, {})
            home = data.get("config.files.vmPathName", "") or ""
            home_meta[vm._moId] = _home_dir(home)
            refs.append(pbm.ServerObjectRef(objectType="virtualMachine", key=vm._moId,
                                            serverUuid=vc))
            for device in data.get("config.hardware.device", []) or []:
                if not isinstance(device, vim.vm.device.VirtualDisk):
                    continue
                path = getattr(device.backing, "fileName", "") or ""
                if f"[{name}]" not in path:
                    continue
                key = f"{vm._moId}:{device.key}"
                refs.append(pbm.ServerObjectRef(objectType="virtualDiskId", key=key,
                                                serverUuid=vc))
                disk_meta[key] = (path, path.rsplit("/", 1)[-1])

        names = _policy_names(pm)
        out: dict[str, str] = {}
        for assoc in pm.PbmQueryAssociatedProfiles(entities=refs):
            policy = ", ".join(names.get(p.uniqueId, p.uniqueId)
                               for p in (assoc.profileId or []))
            if not policy:
                continue
            ref = assoc.object
            if ref.objectType == "virtualDiskId" and ref.key in disk_meta:
                path, base = disk_meta[ref.key]
                out[path] = policy
                out[base] = policy
            elif ref.objectType == "virtualMachine":
                uuid = home_meta.get(ref.key)
                if uuid:
                    out[uuid] = policy
        return out
    except Exception as exc:  # noqa: BLE001 - a fault mid-query drops the column, not the list
        log.debug(f"storage policy query failed: {exc}")
        return {}


def of(policy_map: dict[str, str], entry) -> str:
    """The policy for one listing row, looked up by whichever key the browser gave it."""
    if not policy_map:
        return ""
    return (policy_map.get(entry.path.vsphere)
            or policy_map.get(entry.name)
            or "")
