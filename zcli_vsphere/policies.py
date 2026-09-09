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
# A distinct sentinel, compared with `is`: the cached value can be a pyVmomi managed object
# whose `!=` dereferences the other operand's `_moId`, so `pm != "unset"` raised once the
# cache was warm. Harmless while the column called this once per command; the CRUD path
# calls it many times.
_UNSET = object()


def _pbm(session):
    """A cached PBM profile manager for this session, or ``None`` if it cannot be reached."""
    cached = getattr(session, "_pbm_pm", _UNSET)
    if cached is not _UNSET:
        return cached
    with _lock:
        if getattr(session, "_pbm_pm", _UNSET) is not _UNSET:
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


def _store_of(path: str) -> str:
    """The datastore name out of a `[datastore] dir/file` path — where the object sits now."""
    if path.startswith("[") and "]" in path:
        return path[1:path.index("]")]
    return ""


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


# ── management (SPBM CRUD) ───────────────────────────────────────────────────
#
# The read side above is best-effort — a missing policy column never fails a listing. The
# management side is the opposite: `policy create` that silently did nothing because SPBM
# was unreachable would be worse than an error, so these raise rather than return empty.
# vSAN is the only capability namespace exposed: it is the one a zPod's storage answers to,
# and `--vsan-ftt` plus `--rule` cover its knobs. A built-in (system-created) policy is read
# but never written — the guard is `systemCreatedProfileType`, which vCenter sets on its own
# profiles and leaves empty on yours.

from .errors import UsageError  # noqa: E402

_VSAN = "VSAN"                      # the capability namespace vSAN rules live under
_VSAN_SUBPROFILE = "VSAN sub-profile"   # the label vCenter gives its own — matched so a
#                                         created policy reads the same in the client
_TAG_NS = "http://www.vmware.com/storage/tag"   # the namespace tag-based rules live under
_TAG_SUBPROFILE = "Tag based placement"         # vCenter's own label for a tag subprofile
_TAG_PROP_PREFIX = "com.vmware.storage.tag."     # a tag rule's property id starts with this


def manager(session):
    """The PBM profile manager, or a `UsageError` — for the write path, which must not be
    silent the way the policy column is."""
    pm = _pbm(session)
    if pm is None:
        raise UsageError(
            "storage-policy management needs SPBM (the /pbm/sdk endpoint), which this "
            "vCenter did not answer — an older vCenter, or an account without the privilege")
    return pm


def _requirement_ids(pm):
    from pyVmomi import pbm
    rt = pbm.profile.ResourceType(resourceType=pbm.profile.ResourceTypeEnum.STORAGE)
    return pm.PbmQueryProfile(resourceType=rt, profileCategory="REQUIREMENT")


def _rules_of(content) -> list[dict]:
    """Every capability set on a profile, flattened to `{subprofile, id, value, tag}` rows.

    A tag rule's value is a `DiscreteSet` of tag names and its id names the category; those
    are normalised here — `value` becomes the list of tag names and `tag` the category — so a
    caller renders "tag category: a, b" without knowing the PBM shape. A plain capability
    keeps its scalar value and `tag` is None.
    """
    out: list[dict] = []
    for sub in getattr(getattr(content, "constraints", None), "subProfiles", None) or []:
        for cap in sub.capability or []:
            for con in cap.constraint or []:
                for prop in con.propertyInstance or []:
                    value, tag = prop.value, None
                    if prop.id.startswith(_TAG_PROP_PREFIX):
                        tag = prop.id[len(_TAG_PROP_PREFIX):].rsplit(".property", 1)[0]
                        value = list(getattr(prop.value, "values", []) or [])
                    out.append({"subprofile": sub.name, "id": prop.id,
                                "value": value, "tag": tag})
    return out


def _builtin(content) -> bool:
    """A system-created profile — vCenter's own, read but never written here."""
    return bool(getattr(content, "systemCreatedProfileType", None))


def _describe(content) -> dict:
    return {"id": content.profileId.uniqueId, "name": content.name,
            "description": getattr(content, "description", "") or "",
            "builtin": _builtin(content), "rules": _rules_of(content)}


def catalog(session) -> list[dict]:
    """Every requirement (storage) policy on this vCenter, name-sorted, with its rules."""
    pm = manager(session)
    ids = _requirement_ids(pm)
    contents = pm.PbmRetrieveContent(profileIds=ids) if ids else []
    return sorted((_describe(c) for c in contents), key=lambda d: d["name"].lower())


def find(session, name: str):
    """The profile content object for `name` — exact match, then case-insensitive, and a
    `UsageError` when there is no single answer, so a typo never resolves to the wrong one."""
    pm = manager(session)
    ids = _requirement_ids(pm)
    contents = list(pm.PbmRetrieveContent(profileIds=ids) if ids else [])
    exact = [c for c in contents if c.name == name]
    if len(exact) == 1:
        return pm, exact[0]
    if len(exact) > 1:
        raise UsageError(f"{name!r} names {len(exact)} policies — vCenter allows duplicate "
                         "names; delete or rename in the client first")
    loose = [c for c in contents if c.name.lower() == name.lower()]
    if len(loose) == 1:
        return pm, loose[0]
    if not loose:
        raise UsageError(f"no storage policy named {name!r}")
    raise UsageError(f"{name!r} matches {len(loose)} policies by case — name it exactly")


def vsan_capabilities(session) -> dict[str, tuple[str, str]]:
    """`{capability id: (xsd type, label)}` for the vSAN namespace — what `--rule` may set
    and how each value is typed, read from vCenter rather than hard-coded."""
    pm = manager(session)
    from pyVmomi import pbm
    rt = pbm.profile.ResourceType(resourceType=pbm.profile.ResourceTypeEnum.STORAGE)
    out: dict[str, tuple[str, str]] = {}
    for meta in pm.PbmFetchCapabilityMetadata(resourceType=rt):
        for cap in meta.capabilityMetadata:
            if cap.id.namespace == _VSAN:
                typ = cap.propertyMetadata[0].type.typeName if cap.propertyMetadata \
                    else "XSD_STRING"
                out[cap.id.id] = (typ, cap.summary.label if cap.summary else "")
    return out


def coerce(type_name: str, raw) -> object:
    """A `--rule` value string turned into the type the capability expects."""
    if isinstance(raw, bool):
        return raw
    if type_name == "XSD_INT":
        try:
            return int(str(raw))
        except ValueError:
            raise UsageError(f"{raw!r} is not a whole number") from None
    if type_name == "XSD_BOOLEAN":
        low = str(raw).strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
        raise UsageError(f"{raw!r} is not a true/false value")
    return str(raw)


def _vsan_subprofile(rules: list[tuple[str, object]]):
    """A vSAN subprofile from `(capability id, value)` pairs."""
    from pyVmomi import pbm
    caps = [pbm.capability.CapabilityInstance(
        id=pbm.capability.CapabilityMetadata.UniqueId(namespace=_VSAN, id=cid),
        constraint=[pbm.capability.ConstraintInstance(propertyInstance=[
            pbm.capability.PropertyInstance(id=cid, value=val)])])
        for cid, val in rules]
    return pbm.profile.SubProfileCapabilityConstraints.SubProfile(
        name=_VSAN_SUBPROFILE, capability=caps)


def _tag_subprofile(category: str, tags: list[str]):
    """A tag-based placement subprofile: the datastore must carry one of `tags` in `category`.

    The capability's namespace is fixed and its id is the category name; the property holds a
    `DiscreteSet` of tag names, and the property id is derived from the category — the shape
    vСenter itself writes, confirmed against a probe policy before this was built.
    """
    from pyVmomi import pbm
    values = pbm.capability.types.DiscreteSet()
    values.values = list(tags)
    cap = pbm.capability.CapabilityInstance(
        id=pbm.capability.CapabilityMetadata.UniqueId(namespace=_TAG_NS, id=category),
        constraint=[pbm.capability.ConstraintInstance(propertyInstance=[
            pbm.capability.PropertyInstance(
                id=f"com.vmware.storage.tag.{category}.property", value=values)])])
    return pbm.profile.SubProfileCapabilityConstraints.SubProfile(
        name=_TAG_SUBPROFILE, capability=[cap])


def _constraints(vsan_rules, tag_rules):
    """One constraints object from vSAN capability rules and/or tag rules — a policy may
    carry both (place on a vSAN datastore that also carries a tag)."""
    from pyVmomi import pbm
    subs = []
    if vsan_rules:
        subs.append(_vsan_subprofile(vsan_rules))
    for category, tags in tag_rules:
        subs.append(_tag_subprofile(category, tags))
    return pbm.profile.SubProfileCapabilityConstraints(subProfiles=subs)


def create_policy(session, name: str, description: str, vsan_rules, tag_rules) -> str:
    """Create a requirement policy from vSAN rules and/or tag rules; returns the profile id."""
    pm = manager(session)
    from pyVmomi import pbm
    rt = pbm.profile.ResourceType(resourceType=pbm.profile.ResourceTypeEnum.STORAGE)
    spec = pbm.profile.CapabilityBasedProfileCreateSpec(
        name=name, description=description or "", resourceType=rt, category="REQUIREMENT",
        constraints=_constraints(vsan_rules, tag_rules))
    return pm.PbmCreate(createSpec=spec).uniqueId


def update_policy(session, content, vsan_rules, tag_rules) -> None:
    """Replace a policy's constraints. vCenter reapplies it to everything using it."""
    pm = manager(session)
    from pyVmomi import pbm
    spec = pbm.profile.CapabilityBasedProfileUpdateSpec(
        name=content.name, description=getattr(content, "description", "") or "",
        constraints=_constraints(vsan_rules, tag_rules))
    pm.PbmUpdate(profileId=content.profileId, updateSpec=spec)


def tag_categories(session) -> set[str]:
    """Category names PBM exposes as storage tag capabilities — the ones a `--tag` may use.

    A tag category shows up here only when it is associable with datastores; a VM-only
    category (what the tagging default makes) does not, which is exactly the check `--tag`
    needs before it builds a rule that would never match anything.
    """
    pm = manager(session)
    from pyVmomi import pbm
    rt = pbm.profile.ResourceType(resourceType=pbm.profile.ResourceTypeEnum.STORAGE)
    return {cap.id.id for meta in pm.PbmFetchCapabilityMetadata(resourceType=rt)
            for cap in meta.capabilityMetadata if cap.id.namespace == _TAG_NS}


def ensure_tag(session, category: str, tag: str) -> str:
    """Find-or-create a datastore-associable tag category and the tag in it, via REST.

    Returns the category name. The tagging API's own default makes VM-only categories, which
    a storage policy cannot use, so a category created here is associable with datastores.
    """
    from . import rest
    rc = rest.client_for(session)
    existing = next((c for c in rc.categories().values() if c.name == category), None)
    category_id = existing.id if existing else rc.create_category(
        category, cardinality="SINGLE", types=["Datastore"])
    if not any(t.category_id == category_id and t.name == tag for t in rc.tags().values()):
        rc.create_tag(tag, category_id)
    return category


def delete(session, content) -> None:
    pm = manager(session)
    pm.PbmDelete(profileId=[content.profileId])


def entities_using(session, content) -> dict:
    """What references this policy, grouped by the parent VM.

    The flat counts (`homes`, `disks`, `count`) are the delete guard and the reapply
    warning; `vms` is the deduplicated parent-VM names those reduce to; and `by_vm` carries
    the breakdown a tree wants — for each VM, whether its home is on the policy and which of
    its disks are, named by their file. One property read resolves names and disks together;
    it is best-effort, and a reference that will not resolve keeps its moref.
    """
    pm = manager(session)
    from pyVmomi import vim
    home_morefs, disk_refs = [], []
    for etype, bucket in (("virtualMachine", home_morefs), ("virtualDiskId", disk_refs)):
        try:
            bucket += [ref.key for ref in pm.PbmQueryAssociatedEntity(
                profile=content.profileId, entityType=etype)]
        except Exception as exc:  # noqa: BLE001 - a query fault must not hide the guard
            log.debug(f"in-use query {etype} failed: {exc}")

    disks_by_vm: dict[str, list] = {}
    for ref in disk_refs:
        moref, _, key = ref.partition(":")
        disks_by_vm.setdefault(moref, []).append(int(key) if key.isdigit() else key)

    morefs = sorted(set(home_morefs) | set(disks_by_vm))
    names: dict[str, str] = {}
    home_stores: dict[str, str] = {}
    disk_backing: dict[str, dict] = {}   # moref -> {key: (file, datastore)}
    if morefs:
        try:
            objs = [vim.VirtualMachine(moref, session.si._stub) for moref in morefs]
            got = session.collect_for(
                objs, ("name", "config.files.vmPathName", "config.hardware.device"))
            for moref in morefs:
                data = got.get(moref, {})
                names[moref] = data.get("name", moref)
                home_stores[moref] = _store_of(data.get("config.files.vmPathName", "") or "")
                disk_backing[moref] = {
                    dev.key: ((getattr(dev.backing, "fileName", "") or "").rsplit("/", 1)[-1],
                              _store_of(getattr(dev.backing, "fileName", "") or ""))
                    for dev in data.get("config.hardware.device", []) or []
                    if isinstance(dev, vim.vm.device.VirtualDisk)}
        except Exception as exc:  # noqa: BLE001 - names are a nicety, the count is the guard
            log.debug(f"name/device resolution for in-use policy failed: {exc}")

    by_vm = [{
        "name": names.get(moref, moref), "moref": moref,
        "home": moref in home_morefs, "home_datastore": home_stores.get(moref, ""),
        "disks": [{"key": key,
                   "file": disk_backing.get(moref, {}).get(key, ("", ""))[0],
                   "datastore": disk_backing.get(moref, {}).get(key, ("", ""))[1]}
                  for key in disks_by_vm.get(moref, [])],
    } for moref in morefs]
    return {"homes": len(home_morefs), "disks": len(disk_refs),
            "count": len(home_morefs) + len(disk_refs),
            "vms": [entry["name"] for entry in by_vm], "by_vm": by_vm}
