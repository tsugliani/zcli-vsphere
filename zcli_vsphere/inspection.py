"""What a managed object actually *is*: its type, its properties, its methods.

Every other page in this tool shows a curated view — the fields worth reading, named the
way an operator says them. This is the opposite, and exists for the case those pages
cannot serve: working out what vCenter will accept, what a property is really called, or
why a value on screen is not the value in the API.

SOAP makes this possible without a schema file. pyVmomi carries the whole VMODL type
system in the client: every managed type knows its properties, their types, whether each
is optional and which privilege it needs, plus every method with its parameters and
result. `govc object.inspect` reads the same tables. So the type half costs nothing — no
network at all — and only the *values* need a vCenter.

The values are one batched read. Reading a managed object's attributes one at a time is
one round trip each; the property collector answers for all of them at once, and reports
separately on the ones it would not give — a property refused for want of a privilege is
a fact worth showing rather than an absence to guess at.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pyVmomi import VmomiSupport, vmodl

from .errors import UsageError
from .log import mod

log = mod("inspect")

# The base every managed object shares. Needed as a positive test: a data object answers
# `hasattr(x, "_moId")` truthfully enough to fool a duck-typed check and then raises when
# the attribute is actually read.
ManagedObject = VmomiSupport.ManagedObject

# The default width for a value drawn as one line: a surface that knows how much room it
# has passes its own, so a config blob of thousands of characters is cut to fit the pane
# rather than pushing everything else off, and a wide pane shows more of it. The full value
# is one keystroke away — the inspector's copy carries it untruncated (`width=0`).
PREVIEW = 60

# How many properties a vCenter may reject before we stop asking politely and read them
# one at a time. Each rejection costs one round trip, and a client more than a handful of
# properties ahead of its server is a different problem from a single missing field.
MAX_DROPS = 8


@dataclass
class Prop:
    """One property of a managed type, as VMODL declares it."""

    name: str
    type_name: str
    optional: bool
    privilege: str | None

    @property
    def array(self) -> bool:
        return self.type_name.endswith("[]")


@dataclass
class Param:
    name: str
    type_name: str
    optional: bool


@dataclass
class Method:
    """One operation, with the signature vCenter will check it against."""

    name: str
    params: list[Param]
    result: str
    privilege: str | None

    def signature(self) -> str:
        args = ", ".join(f"{p.name}{'?' if p.optional else ''}: {p.type_name}"
                         for p in self.params)
        return f"{self.name}({args}) → {self.result}"


@dataclass
class TypeInfo:
    """A managed type: what it is called, what it inherits, what it offers."""

    name: str
    wsdl: str
    version: str
    bases: list[str]
    props: list[Prop] = field(default_factory=list)
    methods: list[Method] = field(default_factory=list)


def type_name(kind) -> str:
    """A VMODL type as its readable name, arrays included.

    pyVmomi spells types four different ways depending on where you found them — a class,
    a lazy proxy, an array wrapper, a plain Python type — and every one of them turns up
    in these tables.
    """
    if kind is None:
        return "—"
    array = getattr(kind, "Item", None)
    if array is not None and getattr(kind, "_isArray", False):
        return f"{type_name(array)}[]"
    for attribute in ("_wsdlName", "__name__"):
        found = getattr(kind, attribute, None)
        if isinstance(found, str):
            return found
    text = str(kind)
    return text.rsplit(".", 1)[-1].strip("'>") if "." in text else text


def describe(kind) -> TypeInfo:
    """Everything the client knows about a managed type. No network.

    `kind` is a pyVmomi managed type or an instance of one — an inspector opened on a row
    has the object, and an inspector opened on a type name does not.
    """
    kind = kind if isinstance(kind, type) else type(kind)
    if not hasattr(kind, "_GetPropertyList"):
        # Not a pyVmomi type. The inspector is a window onto VMODL, and a class that is not
        # part of VMODL has no property list to show — the demo fixture's stand-in VM is
        # the case that reaches here. Saying so beats an `AttributeError` rendered into the
        # pane, which is what it did.
        raise UsageError(
            f"{kind.__name__} is not a vSphere managed type",
            detail="the inspector reads VMODL, and this object was not built from it",
        )

    bases = []
    for base in kind.__mro__[1:]:
        name = getattr(base, "_wsdlName", None)
        if name:
            bases.append(name)

    props = [
        Prop(
            name=spec.name,
            type_name=type_name(spec.type),
            optional=bool(spec.flags & VmomiSupport.F_OPTIONAL),
            privilege=spec.privId or None,
        )
        for spec in kind._GetPropertyList()
    ]
    methods = [
        Method(
            name=spec.name,
            params=[Param(name=p.name, type_name=type_name(p.type),
                          optional=bool(p.flags & VmomiSupport.F_OPTIONAL))
                    for p in spec.params],
            result=type_name(spec.result),
            privilege=spec.privId or None,
        )
        for spec in kind._GetMethodList()
    ]
    return TypeInfo(
        name=getattr(kind, "__name__", type_name(kind)),
        wsdl=getattr(kind, "_wsdlName", "?"),
        version=getattr(kind, "_version", "?"),
        bases=bases,
        props=sorted(props, key=lambda p: p.name),
        methods=sorted(methods, key=lambda m: m.name),
    )


def object_of(session, row: dict):
    """The managed object a row stands for, or None when there is nothing to inspect.

    The vCenter is the case worth having: vSphere has no managed object for "the vCenter",
    so its row carries none — but the API does have a root, the `ServiceInstance`, and its
    `content` is the entry point to every manager in the system. Inspecting that is what
    somebody asking to inspect the vCenter means.
    """
    from .vsphere import unwrap

    obj = row.get("obj")
    if obj is not None:
        obj = unwrap(obj)
        if hasattr(type(obj), "_GetPropertyList"):
            return obj
        # A fixture stand-in — the demo's `_ManagedVM` — is not a VMODL type, so its instance
        # cannot be introspected or read; the *type* it stands for can. Inspecting that shows
        # the VMODL structure with no live values, which is the honest thing a fixture has to
        # show and beats "…is not a vSphere managed type" rendered into the pane.
        from .objects import TYPES

        spec = TYPES.get(row.get("tag", ""))
        return spec.vim_type if spec is not None else obj
    if row.get("tag") == "vc":
        return getattr(session, "si", None)
    return None


def _fault_name(missing) -> str:
    """The name of the fault behind a missing property.

    The collector normally wraps it in a `LocalizedMethodFault`, whose `.fault` holds the
    real one — but not always: a `NotSupported` arrives bare, and reaching through it for
    a `.fault` that is not there turned one unreadable property into a branch that showed
    an AttributeError instead of its contents.
    """
    holder = getattr(missing, "fault", None)
    if holder is None:
        return "unavailable"
    fault = getattr(holder, "fault", None) or holder
    return type(fault).__name__


def read(session, obj, names: list[str]) -> tuple[dict[str, Any], dict[str, str]]:
    """Every named property in one round trip, plus the ones vCenter would not give.

    Returns `(values, refused)`. A property in neither is simply unset, which for an
    optional property is an answer rather than a failure — and the distinction between
    "unset" and "you may not read this" is exactly what an inspector is for.
    """
    from .vsphere import unwrap

    obj = unwrap(obj)
    if isinstance(obj, type):
        # Inspecting a type, not an instance (a fixture stand-in resolved to the type it
        # stands for): there are no live values to read, only the structure `describe` gives.
        return {}, {}
    if not names:
        return {}, {}

    spec = vmodl.query.PropertyCollector.FilterSpec(
        objectSet=[vmodl.query.PropertyCollector.ObjectSpec(obj=obj, skip=False)],
        propSet=[vmodl.query.PropertyCollector.PropertySpec(
            type=type(obj), all=False, pathSet=list(names))],
    )
    values: dict[str, Any] = {}
    refused: dict[str, str] = {}
    wanted = list(names)
    result = None
    # A client newer than the vCenter declares properties the server has never heard of —
    # `externallyManagedFolderInfo` on a Folder against 8.0.3 — and the collector rejects
    # the whole request for one of them, naming it. Dropping the named property and asking
    # again keeps this to one read plus a retry, where falling back to attribute access
    # would be a round trip per property: twenty calls to show one folder.
    for _attempt in range(MAX_DROPS):
        spec.propSet[0].pathSet = wanted
        try:
            result = session.content.propertyCollector.RetrievePropertiesEx(
                [spec], vmodl.query.PropertyCollector.RetrieveOptions())
            break
        except vmodl.query.InvalidProperty as exc:
            missing = getattr(exc, "name", None)
            if not missing or missing not in wanted:
                break
            wanted.remove(missing)
            refused[missing] = "unsupported here"
        except vmodl.MethodFault as exc:
            # Anything else: one unreadable property must not cost the whole inspection,
            # so ask for them one at a time — slower, and it answers.
            log.warning(f"batched inspect failed: {getattr(exc, 'msg', exc)}")
            slow, slow_refused = _one_at_a_time(obj, names)
            return slow, {**refused, **slow_refused}

    if result is None:
        return values, refused

    while result is not None:
        for content in result.objects:
            for prop in content.propSet or ():
                values[prop.name] = prop.val
            for missing in content.missingSet or ():
                refused[missing.path] = _fault_name(missing)
        if not result.token:
            break
        result = session.content.propertyCollector.ContinueRetrievePropertiesEx(result.token)
    return values, refused


def _one_at_a_time(obj, names: list[str]) -> tuple[dict[str, Any], dict[str, str]]:
    """The fallback: a round trip per property, so a single refusal cannot hide the rest."""
    values: dict[str, Any] = {}
    refused: dict[str, str] = {}
    for name in names:
        try:
            values[name] = getattr(obj, name)
        except Exception as exc:  # noqa: BLE001 - this is the point of the fallback
            refused[name] = type(exc).__name__
    return values, refused


@dataclass
class Node:
    """One line of the value tree: a name, what it is, and what is inside it."""

    label: str
    type_name: str
    value: Any
    refused: str | None = None

    @property
    def container(self) -> bool:
        """True when there is something to open. Arrays and data objects, not strings."""
        return bool(children(self.value))

    def preview(self, width: int = PREVIEW) -> str:
        return preview(self.value, width) if self.refused is None else f"⨯ {self.refused}"


def children(value: Any) -> list[Node]:
    """What is inside a value: array elements, or a data object's set fields.

    Only the fields that are *set*, because a vim data object declares every optional
    field it could have and an inspector listing two hundred `None`s is worse than one
    listing the eleven that matter. The type view above it says what could be there.
    """
    if value is None or isinstance(value, (str, bytes, int, float, bool)):
        return []
    if isinstance(value, list):
        return [Node(label=f"[{i}]", type_name=type_name(type(item)), value=item)
                for i, item in enumerate(value)]
    if isinstance(value, ManagedObject):
        # A leaf on purpose. A managed object declares properties like a data object, but
        # reading one is a round trip — opening a VM's `datastore` would fetch every
        # property of every datastore, one call each. Inspecting it is a new inspection,
        # asked for deliberately and fetched in one batch like the first.
        return []
    info = getattr(type(value), "_GetPropertyList", None)
    if info is None:
        return []
    out = []
    for spec in info():
        try:
            held = getattr(value, spec.name)
        except Exception:  # noqa: BLE001 - a lazy managed property, left to its own row
            continue
        # `held == []` looks equivalent and is not: a managed object's __eq__ reaches for
        # the other side's `_moId` and raises on a list. Comparing types, not values.
        if held is None or (isinstance(held, list) and not held):
            continue
        out.append(Node(label=spec.name, type_name=type_name(spec.type), value=held))
    return out


def preview(value: Any, width: int = PREVIEW) -> str:
    """One line describing a value, whatever it is.

    `width` is how many cells the surface has for it; `0` means do not cut at all, which is
    what the copy uses so a long string leaves the pane in full rather than with an ellipsis
    a paste would carry.

    A managed object shows its moref, because that is the thing you go on to use; a data
    object shows its type and how many fields it is carrying, because its contents are one
    keystroke away and its size is what you want to know before opening it.
    """
    from .vsphere import moid

    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value if not width or len(value) <= width else value[: width - 1] + "…"
    if isinstance(value, list):
        if not value:
            return "[]"
        return f"[{len(value)}] {type_name(type(value[0]))}"
    if isinstance(value, ManagedObject):
        return f"{type_name(type(value))}:{moid(value)}"
    kept = len(children(value))
    return f"{type_name(type(value))} · {kept} set" if kept else type_name(type(value))


def walk(value: Any, path: str) -> tuple[Any, str | None]:
    """Follow a dotted path into an already-fetched value.

    `config.hardware.numCPU` from the object, not from four more round trips: the batched
    read brought the whole subtree back, so descending it is free.
    """
    current = value
    for part in [p for p in path.split(".") if p]:
        if part.isdigit() and isinstance(current, list):
            index = int(part)
            if index >= len(current):
                return None, f"no element {index}"
            current = current[index]
            continue
        if not hasattr(current, part):
            return None, f"no such field: {part}"
        current = getattr(current, part)
    return current, None
