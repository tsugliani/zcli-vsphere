"""vSphere Data Sets — key/value data on the VM object that the guest reads with no network.

A data set is a named bag of string key/value pairs stored on the *virtual machine object*
in vCenter. The interesting half is the other end: VMware Tools inside the guest can read
those pairs over the hypervisor backdoor, so the data arrives without a route, a port, an
address or a credential. That is the whole point of the feature.

The case it answers is the one that has no other good answer: **configuring a machine you
cannot reach**. A routing appliance, a firewall, an edge node freshly cloned from a
template — it has no address yet, and the thing that would give it one is the thing that
needs a network to arrive. Writing to the VM's vCenter object and having a boot script
inside run ``vmtoolsd --cmd 'datasets-get-entry …'`` closes that loop from the outside.

Inside the guest, with VMware Tools running::

    vmtoolsd --cmd 'datasets-list'
    vmtoolsd --cmd 'datasets-list-keys {"dataset":"com.example.net"}'
    vmtoolsd --cmd 'datasets-get-entry {"dataset":"com.example.net","keys":["address"]}'

**This is a REST-only API.** It does not exist in the Web Services (SOAP) surface and so
not in pyVmomi — there is no ``DataSetsManager`` on ``vim.VirtualMachine`` in any build,
including the 9.1.0.0 one this project pins. Everything here goes over the vSphere
Automation API through :mod:`zcli_vsphere.rest`, whose client already exists for tags. The
paths and field names below were read from the lab vCenter's own metamodel
(``/rest/com/vmware/vapi/metadata/metamodel/service/id:com.vmware.vcenter.vm.data_sets``)
rather than from documentation, and confirmed by calling them.

**Access control is the part that decides whether any of this works**, and getting it wrong
fails silently in the direction that looks like success. Every data set carries two
independent settings, each ``NONE`` / ``READ_ONLY`` / ``READ_WRITE``:

* ``host`` governs the *vCenter* side — these very commands. A data set with
  ``host=READ_ONLY`` accepts no writes from here, and ``host=NONE`` cannot even be read
  back; the entries are still there and still visible to the guest.
* ``guest`` governs the in-guest Tools API. **A data set with ``guest=NONE`` delivers
  nothing.** The write from vCenter succeeds, the read back from vCenter succeeds, the
  operator sees a green tick, and the guest gets ``access-denied`` on every entry. This is
  the failure this module works hardest to prevent: :func:`ensure` defaults ``guest`` to
  ``READ_ONLY``, and :func:`guest_blind` exists so both surfaces can say so out loud.

  Measured against the lab rather than assumed: at ``guest=NONE`` the guest can still
  *enumerate* the data set — ``datasets-list`` returns its name and its description — and
  is refused only on the entries::

      { "result": false, "error-id": "access-denied",
        "error-message": "datasets-get-entry: Access denied to dataset 'com.example.secret'." }

  So ``NONE`` protects the contents and not the existence, and a description is readable by
  the guest whatever the access level says. A description is a label, not a place for a
  secret.

The defaults are deliberately asymmetric — ``host=READ_WRITE`` because the operator is the
author, ``guest=READ_ONLY`` because a guest that can rewrite its own configuration is a
guest that can lie to the next thing that reads it.

**What this refuses to do.** There is no way to read a data set's entries *as the guest
would see them* from here — the host-side and guest-side views are separate access paths
and vCenter will not answer for the other one. So a data set whose ``guest`` access has
been set to ``NONE`` cannot be proven blind by reading it; it can only be reported from its
declared access, which is what :func:`guest_blind` does. Verifying delivery genuinely
requires being inside the guest.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import NotFound, TaskFailed, UsageError
from .log import mod
from .rest import client_for

log = mod("datasets")

# The two access-control fields take one of these. Ordered weakest first, which is the
# order they are offered in and the order that reads correctly in help text.
ACCESS = ("NONE", "READ_ONLY", "READ_WRITE")

# vCenter recommends a reverse-DNS name so two tools do not collide in the same VM's
# namespace — "com.company.project". A default has to exist because the common command is
# `vm guest set web01 address 10.0.0.5` with no ceremony, and it may as well be honest
# about who wrote it.
DEFAULT_SET = "com.zcli.vsphere"

# Straight from the metamodel's own field documentation. Checked here rather than sent,
# because vCenter's answer to an oversized key is a 400 with the byte count and not the
# name of the thing that was too long.
MAX_KEY = 4096
MAX_VALUE = 1024 * 1024
MAX_DESCRIPTION = 1024

# Data sets are a vSphere 8.0 U2 feature and additionally need the *virtual machine* to be
# on hardware version 20 or newer. The second half catches people out: the vCenter supports
# it, the host supports it, and a VM cloned from a template built in 2019 does not.
MIN_HARDWARE = 20


@dataclass(frozen=True)
class DataSet:
    """One data set on one VM, as vCenter describes it."""

    name: str
    description: str = ""
    host: str = "READ_WRITE"
    guest: str = "READ_ONLY"
    used: int = 0
    omit_from_snapshot_and_clone: bool = False
    keys: list[str] = field(default_factory=list)

    @property
    def guest_readable(self) -> bool:
        """Whether anything inside the guest can see this at all."""
        return self.guest in ("READ_ONLY", "READ_WRITE")

    def as_json(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "host_access": self.host,
            "guest_access": self.guest,
            "guest_readable": self.guest_readable,
            "used_bytes": self.used,
            "omit_from_snapshot_and_clone": self.omit_from_snapshot_and_clone,
            "keys": list(self.keys),
        }


@dataclass(frozen=True)
class Entry:
    """One key/value pair, carrying the data set it came from."""

    dataset: str
    key: str
    value: str

    def as_json(self) -> dict:
        return {"dataset": self.dataset, "key": self.key, "value": self.value,
                "bytes": len(self.value.encode()), "lines": len(self.value.splitlines()) or 1}


# ── transport ────────────────────────────────────────────────────────────────


def _root(moref: str) -> str:
    return f"/api/vcenter/vm/{moref}/data-sets"


def _reason(payload) -> str:
    """vCenter's own sentence out of a vAPI error body.

    The REST errors are ``{"error_type": …, "messages": [{"default_message": …}]}``, and the
    message is a real sentence written for a person. Losing it to `str(payload)` is how an
    operator ends up reading a Python dict repr with a stack of `args: []` in it.
    """
    if isinstance(payload, dict):
        for message in payload.get("messages") or []:
            text = (message.get("default_message") or message.get("localized") or "").strip()
            if text:
                return text
    return ""


def _privileges(payload) -> str:
    """The privilege names out of an UNAUTHORIZED body's ``args``.

    vCenter puts them in the argument list rather than the sentence:
    ``"object: vm-1018 privileges: VirtualMachine.DataSets.DataSetList"``. Naming them turns
    "denied" into something the person holding the ticket can ask for.
    """
    found: list[str] = []
    if isinstance(payload, dict):
        for message in payload.get("messages") or []:
            for arg in message.get("args") or []:
                _, sep, tail = str(arg).partition("privileges:")
                if sep:
                    found.extend(p.strip() for p in tail.split(",") if p.strip())
    return ", ".join(dict.fromkeys(found))


def _fault(status: int, payload, method: str, path: str, *, collection: bool) -> Exception:
    """Turn one REST failure into the error that names the actual problem.

    Four of these are worth telling apart, because the fix for each is different and none
    of them is "try again":
    """
    kind = (payload or {}).get("error_type", "") if isinstance(payload, dict) else ""
    reason = _reason(payload)

    if status == 404 and collection:
        # The VM was resolved through the inventory before we got here, so it exists. A
        # vCenter that does not route this path is a vCenter that does not have the
        # feature — which is the honest reading of a 404 on the collection endpoint, and a
        # far better answer than the AttributeError this used to be on a 7.0.
        return UsageError(
            "this vCenter does not support data sets",
            detail="the /api/vcenter/vm/{vm}/data-sets endpoint is not routed here",
            hint="data sets need vCenter and ESXi 8.0 U2 or newer",
        )
    if status == 404:
        return NotFound(reason or "no such data set or key")
    if kind == "UNSUPPORTED" or status == 400 and not reason:
        # The metamodel documents exactly two causes for this one, and an operator cannot
        # tell which from the sentence vCenter sends ("The operation is not supported.").
        return UsageError(
            "this VM cannot hold data sets",
            detail="vCenter answered UNSUPPORTED, which means either the VM's virtual "
                   f"hardware is older than version {MIN_HARDWARE} or its ESXi host is "
                   "older than 8.0 U2",
            hint="zcli-vsphere vm info <vm> shows the hardware version",
        )
    if status in (401, 403):
        wanted = _privileges(payload)
        return UsageError(
            "permission denied on data sets",
            detail=(f"this account is missing {wanted}" if wanted else reason) or None,
            hint="the privileges are VirtualMachine.DataSets.*",
        )
    return TaskFailed(reason or f"{method} {path} failed",
                      detail=f"HTTP {status}" + (f" {kind}" if kind else ""))


def _ask(session, method: str, path: str, *, json=None, params=None, collection: bool = False):
    """One REST round trip, with the failure translated rather than stringified."""
    status, payload, _ = client_for(session).request(method, path, json=json, params=params)
    if status >= 400:
        raise _fault(status, payload, method, path, collection=collection)
    return payload


# ── reading ──────────────────────────────────────────────────────────────────


def names(session, moref: str) -> list[str]:
    """Just the data set names on a VM, in vCenter's order."""
    listing = _ask(session, "GET", _root(moref), collection=True) or []
    return [row.get("data_set") or row.get("name", "") for row in listing]


def info(session, moref: str, name: str, *, with_keys: bool = True) -> DataSet:
    """One data set, with its access control and — by default — its keys.

    The keys come from a second call because vCenter's ``info`` does not carry them, only
    the byte total. They are worth the round trip: a data set's whole content is its keys,
    and a listing that shows a size but not what is in it answers nothing.
    """
    data = _ask(session, "GET", f"{_root(moref)}/{name}") or {}
    return DataSet(
        name=data.get("name", name),
        description=data.get("description", "") or "",
        host=data.get("host", "") or "NONE",
        guest=data.get("guest", "") or "NONE",
        used=int(data.get("used", 0) or 0),
        omit_from_snapshot_and_clone=bool(data.get("omit_from_snapshot_and_clone", False)),
        keys=sorted(keys(session, moref, name)) if with_keys else [],
    )


def sets(session, moref: str, *, with_keys: bool = True) -> list[DataSet]:
    """Every data set on a VM, fully described.

    One call for the list and one per data set for the access control, which the summary
    endpoint leaves out — and the access control is the single most important thing about a
    data set, so a listing without it would be a listing nobody could act on. VMs carry a
    handful of these, not hundreds.
    """
    return [info(session, moref, name, with_keys=with_keys) for name in names(session, moref)]


def keys(session, moref: str, name: str) -> list[str]:
    """The keys in one data set. vCenter returns a set; the order here is its order."""
    return list(_ask(session, "GET", f"{_root(moref)}/{name}/entries") or [])


def get(session, moref: str, name: str, key: str) -> str:
    """One value, whole. Never trimmed, never decoded — vCenter stores strings."""
    value = _ask(session, "GET", f"{_root(moref)}/{name}/entries/{key}")
    return "" if value is None else str(value)


def entries(session, moref: str, name: str) -> list[Entry]:
    """Every key and value in one data set, sorted by key."""
    return [Entry(dataset=name, key=key, value=get(session, moref, name, key))
            for key in sorted(keys(session, moref, name))]


def all_entries(session, moref: str) -> list[Entry]:
    """Every entry in every data set on the VM — what ``get-all`` prints."""
    found: list[Entry] = []
    for name in names(session, moref):
        found.extend(entries(session, moref, name))
    return found


def guest_blind(items) -> list[str]:
    """The names of the data sets the guest cannot see, out of `DataSet`s or one of them.

    Its own function because both surfaces need to say the same thing and because the
    condition is easy to get subtly wrong: ``READ_WRITE`` is *more* than readable, so a
    truth test on the string is not the check.
    """
    if isinstance(items, DataSet):
        items = [items]
    return [item.name for item in items if not item.guest_readable]


# ── writing ──────────────────────────────────────────────────────────────────


def _validate(key: str = "", value: str = "", description: str = "") -> None:
    """Refuse what vCenter would refuse, but by name.

    Sizes are in *bytes* rather than characters, which matters the moment a value holds
    anything outside ASCII — a 600-character UTF-8 description can be over the 1024-byte
    limit, and vCenter's own complaint names neither the field nor the encoding.
    """
    if key and len(key.encode()) > MAX_KEY:
        raise UsageError(f"key is {len(key.encode())} bytes; the limit is {MAX_KEY}")
    if value and len(value.encode()) > MAX_VALUE:
        raise UsageError(f"value is {len(value.encode())} bytes; the limit is {MAX_VALUE}",
                         hint="a data set entry is for configuration, not for a payload")
    if description and len(description.encode()) > MAX_DESCRIPTION:
        raise UsageError(
            f"description is {len(description.encode())} bytes; the limit is {MAX_DESCRIPTION}")


def check_access(*values: str) -> None:
    """Reject a misspelt access level here rather than as a 400 from vCenter."""
    for value in values:
        if value is not None and value not in ACCESS:
            raise UsageError(f"unknown access level {value!r}",
                             detail="one of " + ", ".join(ACCESS))


def create(session, moref: str, name: str, *, description: str = "",
           host: str = "READ_WRITE", guest: str = "READ_ONLY",
           omit_from_snapshot_and_clone: bool = False) -> str:
    """Create a data set. All four fields are required by the API, defaults or not."""
    check_access(host, guest)
    _validate(description=description)
    _ask(session, "POST", _root(moref), collection=True, json={
        "name": name,
        "description": description,
        "host": host,
        "guest": guest,
        "omit_from_snapshot_and_clone": omit_from_snapshot_and_clone,
    })
    log.info(f"{moref}: created data set {name} host={host} guest={guest}")
    return name


def update(session, moref: str, name: str, *, description: str | None = None,
           host: str | None = None, guest: str | None = None,
           omit_from_snapshot_and_clone: bool | None = None) -> list[str]:
    """Change an existing data set's access control or description. Returns what changed."""
    check_access(*(v for v in (host, guest) if v is not None))
    if description is not None:
        _validate(description=description)
    spec = {"description": description, "host": host, "guest": guest,
            "omit_from_snapshot_and_clone": omit_from_snapshot_and_clone}
    spec = {k: v for k, v in spec.items() if v is not None}
    if not spec:
        return []
    _ask(session, "PATCH", f"{_root(moref)}/{name}", json=spec)
    log.info(f"{moref}: updated data set {name} {spec}")
    return sorted(spec)


def ensure(session, moref: str, name: str, *, description: str = "",
           host: str | None = None, guest: str | None = None,
           omit_from_snapshot_and_clone: bool | None = None) -> tuple[DataSet, str]:
    """Get the data set, creating it if it is not there. Returns it and what happened.

    The ergonomic half of ``set``: an operator writing one key should not have to declare a
    container first, and the container has exactly one interesting decision in it, which
    this makes on their behalf with the safe answer — the guest may read, the guest may not
    write. An access level given explicitly is applied either way, so the same command that
    creates a data set correctly also *corrects* one that already exists.
    """
    existing = names(session, moref)
    if name not in existing:
        create(session, moref, name, description=description,
               host=host or "READ_WRITE", guest=guest or "READ_ONLY",
               omit_from_snapshot_and_clone=bool(omit_from_snapshot_and_clone))
        return info(session, moref, name), "created"

    changed = update(session, moref, name,
                     description=description or None, host=host, guest=guest,
                     omit_from_snapshot_and_clone=omit_from_snapshot_and_clone)
    return info(session, moref, name), ("updated " + ", ".join(changed) if changed else "existing")


def put(session, moref: str, name: str, key: str, value: str) -> None:
    """Write one entry.

    The value goes on the wire as a **bare JSON string** — the metamodel marks the ``value``
    parameter ``Body: true``, so the body of the PUT is ``"10.0.0.5"`` and not
    ``{"value": "10.0.0.5"}``. The wrapper form is accepted by nothing and fails as a 400
    that says only that the input was unexpected.
    """
    _validate(key=key, value=value)
    _ask(session, "PUT", f"{_root(moref)}/{name}/entries/{key}", json=value)
    log.info(f"{moref}: set {name}/{key} ({len(value.encode())} bytes)")


def delete(session, moref: str, name: str, key: str) -> None:
    """Remove one entry. The data set stays, even when it is left empty."""
    _ask(session, "DELETE", f"{_root(moref)}/{name}/entries/{key}")
    log.info(f"{moref}: deleted {name}/{key}")


def delete_set(session, moref: str, name: str, *, force: bool = True) -> None:
    """Remove a whole data set and everything in it.

    ``force`` is vCenter's own flag for "delete it even though it still has entries", and
    it defaults to true here because the alternative is a command that refuses with an
    error the operator can only answer by passing a flag they were not told about. The
    protection against deleting something in use belongs at the confirmation prompt, where
    the operator can see what they are about to lose — not in a second flag.
    """
    _ask(session, "DELETE", f"{_root(moref)}/{name}", params={"force": str(bool(force)).lower()})
    log.info(f"{moref}: deleted data set {name} (force={force})")


__all__ = ["ACCESS", "DEFAULT_SET", "MAX_KEY", "MAX_VALUE", "MIN_HARDWARE", "DataSet",
           "Entry", "all_entries", "check_access", "create", "delete", "delete_set",
           "ensure", "entries", "get", "guest_blind", "info", "keys", "names", "put",
           "sets", "update"]
