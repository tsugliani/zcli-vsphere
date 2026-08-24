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

**There is no batch write.** The metamodel offers ``entries.set(vm, data_set, key, value)``
and nothing wider, so a bundle of six keys is six round trips — checked against the lab's
own metamodel rather than assumed::

    com.vmware.vcenter.vm.data_sets          get, create, update, list, delete
    com.vmware.vcenter.vm.data_sets.entries  set, get, list, delete

That makes a partial write the hazard of setting many keys at once, and an appliance
holding an address with no gateway is worse off than one holding nothing, because the first
looks configured. So :func:`check_entries` refuses everything refusable before the first
call goes out, and :func:`put_many` stops on the first refusal vCenter makes and names
every key that never went.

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

# Checked here rather than sent, and this is the reason: vCenter's answer to anything
# oversized is the *same* sentence whichever field it was —
#
#     "Data set operation on Virtual Machine 'vm-3012:2c8f…' failed due to invalid argument."
#
# It names the VM, and then neither the key, nor the field, nor the ceiling, nor the size
# that was sent. So the limits live here and the refusal is written locally, where it can
# say which key and what the number is.
#
# **Measured against a live vCenter, not read.** Each was bisected by writing at the
# boundary until it refused (8.0.3 build 25413364), and one of the three was wrong:
#
#     key           4096 B accepted, 4097 refused
#     value      1048576 B accepted, 1048577 refused   (1 MB exactly)
#     description   4096 B accepted, 4097 refused
#
# The description had been 1024 here, from the metamodel's field documentation, and this
# tool was refusing descriptions that vCenter accepts — a limit invented on the operator's
# behalf, which is the same class of fault as one silently exceeded.
MAX_KEY = 4096
MAX_VALUE = 1024 * 1024
MAX_DESCRIPTION = 4096

# **There is no aggregate cap worth relying on.** Forty 1 MB entries went into one data set
# without a refusal — 40 MB on one VM's vCenter object, `used` climbing linearly the whole
# way — so nothing on the vCenter side stops a script filling it. The per-entry ceilings
# above are the only limits this API enforces; the judgement about how much configuration
# belongs on a VM object is the operator's, and this is a bad place to discover that it was
# the wrong one.
MAX_TESTED_TOTAL = 40 * 1024 * 1024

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


def check_entries(items) -> None:
    """Validate a whole bundle before a single byte of it is sent.

    There is no batch call — the metamodel offers ``entries.set(vm, data_set, key, value)``
    and nothing wider — so a bundle of six keys is six round trips, and the sixth is where
    an over-long value would be found if each were checked as it went. That leaves five
    keys written and a data set the guest reads as complete when it is not.

    Everything checkable without vCenter is therefore checked up front — an empty key, and
    the two size limits, in bytes. What is left to fail mid-flight is what only vCenter can
    refuse, and :func:`put_many` stops on the first of those and says which keys never went.
    """
    for key, value in items:
        if not key:
            raise UsageError("a key cannot be empty",
                             hint="an empty key is legal JSON and is not a data set entry")
        _validate(key=key, value=value)


@dataclass(frozen=True)
class Written:
    """What became of one key in a bundle. ``error`` is empty when it was written."""

    key: str
    value: str
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error

    def as_json(self) -> dict:
        return {"key": self.key, "written": self.ok, "bytes": len(self.value.encode()),
                "lines": len(self.value.splitlines()) or 1,
                "error": self.error or None}


def put_many(session, moref: str, name: str, items, *, progress=None) -> list[Written]:
    """Write a bundle of entries, in order, stopping at the first refusal.

    **Stopping is the point.** Carrying on past a refusal writes the rest of the bundle
    into a data set the operator will be told failed, and the guest boots against half a
    network configuration — an address with no gateway is worse than no address at all,
    because the first one looks configured. So the first failure ends the run, and every
    key after it comes back unwritten and named rather than silently absent.

    Returns one :class:`Written` per key in the bundle, including the ones never attempted,
    so a caller can report the whole plan against what happened to it.

    `progress(done, total, key)` is called before each write. There is no batch call, so a
    bundle of two hundred keys is two hundred round trips — about eighteen seconds against
    a lab vCenter, measured — and a caller that shows nothing for that long is
    indistinguishable from one that has hung.
    """
    items = list(items)
    done: list[Written] = []
    for index, (key, value) in enumerate(items):
        if progress is not None:
            progress(index, len(items), key)
        try:
            put(session, moref, name, key, value)
        except Exception as exc:  # noqa: BLE001 - reported per key, then re-raised by the caller
            from .errors import fault_text

            log.warning(f"{moref}: {name}/{key} refused — {fault_text(exc)}")
            done.append(Written(key=key, value=value, error=fault_text(exc) or str(exc)))
            done += [Written(key=k, value=v, error="not attempted")
                     for k, v in items[index + 1:]]
            return done
        done.append(Written(key=key, value=value))
    return done


# ── reading a bundle out of what a script can emit ───────────────────────────


def entries_from_json(text: str) -> list[tuple[str, str]]:
    """A flat ``{"key": "value"}`` object, in the order it was written.

    The shape a script or a CI job already emits, which is why it is the one accepted.
    Values must be **strings** and are never coerced: JSON has a number type and a data set
    has not, so ``{"vlan": 100}`` is a bundle whose author believes vCenter stores integers.
    Writing ``"100"`` for them would work today and make the guest's ``[ "$vlan" = "100" ]``
    a coincidence rather than a contract. Refused, by name and by type.
    """
    import json as jsonlib

    try:
        data = jsonlib.loads(text)
    except ValueError as exc:
        raise UsageError(f"not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise UsageError(f"expected a JSON object of key/value pairs, got {_kind(data)}",
                         hint='{"address": "10.0.0.5/24", "gateway": "10.0.0.1"}')
    out: list[tuple[str, str]] = []
    for key, value in data.items():
        if not isinstance(value, str):
            raise UsageError(f'the value for "{key}" is {_kind(value)}, not a string',
                             detail="a data set entry is a string; vCenter stores nothing "
                                    "else and this will not guess an encoding for you",
                             hint=f'write it as "{key}": "…"')
        out.append((key, value))
    return out


def entries_from_env(text: str) -> list[tuple[str, str]]:
    """``KEY=value`` lines, the shape an ``.env`` file and ``printenv`` already have.

    Blank lines and ``#`` comments are skipped, the value is everything after the first
    ``=`` and is never stripped of anything but the line ending, and quotes are left alone —
    a value of ``"10.0.0.5"`` here has quotes in it, because this is not a shell and
    pretending otherwise is how a guest ends up parsing them off.

    One line is one value, so nothing multi-line fits: that is what ``--from-json`` is for.
    """
    out: list[tuple[str, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = raw.partition("=")
        if not sep:
            raise UsageError(f"line {number} is not KEY=value: {line}")
        key = key.strip()
        if not key:
            raise UsageError(f"line {number} has no key before the =")
        out.append((key, value))
    return out


def entries_from_pairs(pairs) -> list[tuple[str, str]]:
    """``key=value`` as typed on the command line, split on the **first** ``=`` only.

    So ``--set url=https://x/?a=b`` is one pair and not a parse error, and ``--set motd=``
    is a deliberate empty value rather than a missing one.
    """
    out: list[tuple[str, str]] = []
    for pair in pairs or ():
        key, sep, value = pair.partition("=")
        if not sep:
            raise UsageError(f"--set takes key=value, got {pair!r}",
                             hint="--set address=10.0.0.5/24")
        if not key.strip():
            raise UsageError(f"--set has no key before the =: {pair!r}")
        out.append((key.strip(), value))
    return out


def merge(*sources) -> list[tuple[str, str]]:
    """Several bundles into one: last value wins, first position holds.

    The order matters because the useful invocation is a file plus an override —
    ``--from-json base.json --set hostname=edge07`` — and the override has to win. Position
    is kept from where the key first appeared so the report reads in the order of the file
    somebody wrote, rather than reordering itself around whichever key was overridden.

    One rule, applied within a source as well as across them: a key given twice anywhere is
    written once, with the last value. The alternative — refusing a repeat inside one source
    and honouring it across two — is a distinction the operator cannot see in what they
    typed, and it would make a generated command line fail for a reason nothing shows.
    """
    order: list[str] = []
    values: dict[str, str] = {}
    for source in sources:
        for key, value in source or ():
            if key not in values:
                order.append(key)
            values[key] = value
    return [(key, values[key]) for key in order]


def _kind(value) -> str:
    """What a JSON value is, in the words the file used rather than Python's."""
    return {bool: "a boolean", int: "a number", float: "a number", type(None): "null",
            list: "an array", dict: "an object", str: "a string"}.get(
                type(value), type(value).__name__)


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
           "Entry", "Written", "all_entries", "check_access", "check_entries", "create",
           "delete", "delete_set", "ensure", "entries", "entries_from_env",
           "entries_from_json", "entries_from_pairs", "get", "guest_blind", "info", "keys",
           "merge", "names", "put", "put_many", "sets", "update"]
