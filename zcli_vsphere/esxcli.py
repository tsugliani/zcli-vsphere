"""Run a host's ``esxcli`` over the SOAP API, without an ssh session.

The mechanism is the one ``esxcli`` itself uses on the wire, and PowerCLI's
``Get-EsxCli`` behind it: every ``esxcli`` command is a managed method on the host —
``vim.EsxCLI.<namespace>.<verb>`` — dispatched through a *ManagedMethodExecuter*
retrieved from the ``HostSystem``, arguments serialized as XML, output returned as XML.

Two things this pyVmomi wheel does not ship make it look impossible at first, and neither
is: the ``vmodl.reflect`` types are absent, and ``HostSystem.RetrieveManagedMethodExecuter``
with them. Both are added back here, exactly as the old pyVmomi "internal" bindings did —
four dynamic type registrations plus one method grafted onto the already-built
``HostSystem`` class. That injection, rather than re-registering the type, is deliberate:
by the time this module is imported the app has long since built ``vim.HostSystem`` (the
inventory layer uses it at startup), and pyVmomi caches a managed type the first time it is
built, so a second ``CreateManagedType`` for it raises `Duplicate wsdl method` and changes
nothing. Injecting the one method onto the live class is idempotent and leaves every other
method intact — verified against the lab by reading a host's name straight after.

The registration mutates pyVmomi's *global* type registry. It is guarded so it runs once
and so a repeat is a no-op, and pinned by a live test (`system version get` against a real
host) that fails loudly if a future wheel changes any of these internal shapes.

Nothing here reads the recorded estate: an esxcli call is a live round trip to a host, so —
like the mutating commands and `host ssh` — it is absent from the `--json` and call-budget
recordings, which replay a vCenter that has no esxcli handler.
"""

from __future__ import annotations

import contextlib
import threading
import xml.etree.ElementTree as ET
from typing import Any
from xml.sax.saxutils import escape

from pyVmomi import VmomiSupport as _V
from pyVmomi import vim

from .errors import ZcliError

_XSI_TYPE = "{http://www.w3.org/2001/XMLSchema-instance}type"

# The two verbs that only read. Everything else an esxcli namespace exposes — set, add,
# remove, load, up, install, … — can change the host, so the command treats it as mutating
# and confirms first. An allow-list of the safe pair, not a block-list of the dangerous
# ones: a verb nobody here has heard of is the one to be careful with, not the one to wave
# through.
READ_VERBS = frozenset({"get", "list"})

_registered = False
_lock = threading.Lock()


class EsxcliError(ZcliError):
    """An esxcli call the host or vCenter refused. `detail` carries the fault text.

    ``unknown`` is set when the host refused because the moid or method did not exist —
    the shape a namespace typed as a command, or a mistyped verb, takes on the wire. The
    command reads it to offer the listing of what *is* there rather than a bare error.
    """

    exit_code = 5
    label = "esxcli"

    def __init__(self, *args, unknown: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.unknown = unknown


# ── the reflection bindings this wheel does not ship ─────────────────────────
def register() -> None:
    """Add the reflect types and the host getter to pyVmomi's type system. Once.

    Idempotent in both senses that matter: the module-level guard makes a repeat call free,
    and the injection itself checks the class before touching it, so even a fresh registry
    that already has the getter is left alone.
    """
    global _registered
    if _registered:
        return
    with _lock:
        if _registered:
            return
        opt = _V.F_OPTIONAL
        v2 = "vmodl.version.version2"
        base = "vmodl.reflect.ManagedMethodExecuter"

        # Only register a type the registry does not already carry: a second process-wide
        # import, or a test that reset less than it thought, must not raise here.
        if not _has_vmodl_type(f"{base}.SoapArgument"):
            _V.CreateDataType(f"{base}.SoapArgument", "ReflectManagedMethodExecuterSoapArgument",
                              "vmodl.DynamicData", v2,
                              [("name", "string", v2, 0), ("val", "string", v2, 0)])
            _V.CreateDataType(f"{base}.SoapFault", "ReflectManagedMethodExecuterSoapFault",
                              "vmodl.DynamicData", v2,
                              [("faultMsg", "string", v2, 0), ("faultDetail", "string", v2, opt)])
            _V.CreateDataType(f"{base}.SoapResult", "ReflectManagedMethodExecuterSoapResult",
                              "vmodl.DynamicData", v2,
                              [("response", "string", v2, opt), ("fault", f"{base}.SoapFault", v2, opt)])
            _V.CreateManagedType(base, "ReflectManagedMethodExecuter", "vmodl.ManagedObject", v2, [],
                                 [("executeSoap", "ExecuteSoap", v2,
                                   (("moid", "string", v2, 0, None),
                                    ("version", "string", v2, 0, None),
                                    ("method", "string", v2, 0, None),
                                    ("argument", f"{base}.SoapArgument[]", v2, opt, None)),
                                   (0, f"{base}.SoapResult", f"{base}.SoapResult"), None, None)])

        _inject_host_getter(base)
        _registered = True


def _has_vmodl_type(name: str) -> bool:
    try:
        _V.GetVmodlType(name)
        return True
    except KeyError:
        return False


def _inject_host_getter(result_type: str) -> None:
    """Graft ``RetrieveManagedMethodExecuter`` onto the live ``vim.HostSystem`` class.

    Reproduces what ``LoadManagedType`` does for one method: a ``LazyObject`` describing it,
    a ``ManagedMethod`` bound to it, the wsdl-namespace registration, the ``_methodInfo``
    entry, and the two class attributes pyVmomi looks methods up under. Guarded on the
    method already being present so it is a no-op the second time.
    """
    if hasattr(vim.HostSystem, "RetrieveManagedMethodExecuter"):
        return
    info = _V.LazyObject(
        name="RetrieveManagedMethodExecuter", typeName="vim.HostSystem",
        wsdlName="RetrieveManagedMethodExecuter", version="vmodl.version.version2",
        params=(), isTask=False, resultFlags=0,
        resultName=result_type, methodResultName=result_type, privId=None, faults=[])
    method = _V.ManagedMethod(info)
    namespace = _V.GetInternedWsdlNamespace(info.version)
    _V._SetWsdlMethod(namespace, info.wsdlName, method)
    vim.HostSystem._methodInfo["RetrieveManagedMethodExecuter"] = info
    vim.HostSystem.RetrieveManagedMethodExecuter = method


# ── deriving the wire names (pure) ───────────────────────────────────────────
def is_read(verb: str) -> bool:
    """Whether a verb only reads. `get` and `list`; everything else is treated as change."""
    return verb in READ_VERBS


def split_command(tokens: list[str]) -> tuple[list[str], str, list[tuple[str, str]]]:
    """An esxcli command line as ``(namespace, verb, options)``.

    esxcli grammar is ``<namespace…> <verb> [--opt value | --opt=value | --flag]…``. The
    path is the leading run of bare words; the verb is its last word; the rest are options.
    A ``--opt`` with no value — trailing, or followed by another option — is a boolean and
    becomes ``true``, which is the spelling esxcli's own booleans take.
    """
    from .errors import UsageError

    path: list[str] = []
    options: list[tuple[str, str]] = []
    index = 0
    while index < len(tokens) and not tokens[index].startswith("-"):
        path.append(tokens[index])
        index += 1
    while index < len(tokens):
        token = tokens[index]
        if not token.startswith("-"):
            raise UsageError(f"unexpected argument {token!r} after options",
                             hint="esxcli options come after the command: … set --enabled true")
        if "=" in token:
            flag, value = token.split("=", 1)
            options.append((_option_name(flag), value))
        elif index + 1 < len(tokens) and not tokens[index + 1].startswith("-"):
            options.append((_option_name(token), tokens[index + 1]))
            index += 1
        else:
            options.append((_option_name(token), "true"))
        index += 1

    if not path:
        raise UsageError("no esxcli command given",
                         hint="zcli-vsphere host esxcli <host> -- system version get")
    if len(path) < 2:
        raise UsageError(f"{' '.join(path)!r} is a namespace, not a command",
                         hint="name the verb too, e.g. system version get")
    return path[:-1], path[-1], options


def _option_name(flag: str) -> str:
    """An esxcli long option as its vSphere parameter name: ``--ruleset-id`` → ``rulesetId``.

    vSphere names every method parameter in camelCase; esxcli spells the same option with
    hyphens. Strip the dashes and camel-case what they separated.

    The result is interpolated *raw* into an XML tag in `run` — ``<name>value</name>`` — so
    it is validated here: a real option is letters and digits, and anything else (a stray
    ``<`` or ``>``, a space) would make the request malformed rather than mean anything. It
    is a `UsageError`, not a silent broken call: the caller already has esxcli, so this buys
    no access, but a confusing fault is worse than a clear "that is not an option name".
    """
    from .errors import UsageError

    parts = flag.lstrip("-").split("-")
    name = parts[0] + "".join(word[:1].upper() + word[1:] for word in parts[1:] if word)
    if not (name and name[0].isalpha() and name.isalnum()):
        raise UsageError(f"{flag!r} is not a valid esxcli option name",
                         hint="an option is letters and digits, hyphenated: --ruleset-id")
    return name


def moid_for(namespace: list[str]) -> str:
    """The handler moref for a namespace: ``ha-cli-handler-<namespace joined by dashes>``."""
    return "ha-cli-handler-" + "-".join(namespace)


def method_for(namespace: list[str], verb: str) -> str:
    """The managed-method name: ``vim.EsxCLI.<namespace dotted>.<verb>``."""
    return "vim.EsxCLI." + ".".join([*namespace, verb])


# ── invocation (live) ────────────────────────────────────────────────────────
def run(session, host, namespace: list[str], verb: str,
        options: list[tuple[str, str]]) -> Any:
    """One esxcli command against one host. Returns a dict, a list of dicts, or a scalar.

    Retried once through the session so a dropped connection reconnects rather than
    surfacing as an error, exactly as every other read here is.
    """
    register()
    version = f"urn:vim25/{session.content.about.apiVersion}"
    moid, method = moid_for(namespace), method_for(namespace, verb)
    arg_type = _V.GetVmodlType("vmodl.reflect.ManagedMethodExecuter.SoapArgument")
    arguments = [arg_type(name=name, val=f"<{name}>{escape(value)}</{name}>")
                 for name, value in options]

    def call():
        executer = host.RetrieveManagedMethodExecuter()
        return executer.ExecuteSoap(moid=moid, version=version, method=method,
                                    argument=arguments)

    from .errors import fault_text

    try:
        result = session.retrying(call)
    except Exception as exc:  # noqa: BLE001 - a malformed command is a vmodl fault, reported clean
        # `moid` or `method` invalid is the host saying "no such command" — a namespace
        # given where a command goes, or a mistyped verb. The command turns that into a
        # listing of what is there; any other fault is the operator's to read.
        unknown = getattr(exc, "invalidProperty", None) in ("moid", "method")
        raise EsxcliError(f"esxcli {' '.join([*namespace, verb])} was refused",
                          detail=fault_text(exc), unknown=unknown,
                          hint="check the command against `esxcli … --help` on the host") from exc

    if result.fault:
        raise EsxcliError(f"esxcli {' '.join([*namespace, verb])} failed on the host",
                          detail=_fault_message(result.fault))
    return parse_response(result.response or "")


def _fault_message(fault) -> str:
    """The sentence the host actually gave, out of an esxcli fault.

    ``faultMsg`` is always the unlocalised key ``EsxCLI.CLIFault.summary`` — useless to an
    operator. The real reason — "No BMC Device found", "must be specified by --volume-label"
    — is an ``errMsg`` inside the ``faultDetail`` XML, which is exactly what the host's own
    esxcli prints. Read that; fall back to the key only if it is not there.
    """
    detail = getattr(fault, "faultDetail", None)
    if detail:
        try:
            for element in ET.fromstring(detail).iter():
                if element.tag.rsplit("}", 1)[-1] == "errMsg" and (element.text or "").strip():
                    return element.text.strip()
        except ET.ParseError:
            pass
    return getattr(fault, "faultMsg", None) or "the host reported a fault"


# ── parsing the XML result (pure) ────────────────────────────────────────────
def parse_response(xml_text: str) -> Any:
    """An esxcli XML response as Python: a list of rows, one row, or a scalar.

    The wire shape is regular. A table is ``ArrayOfDataObject`` holding one ``DataObject``
    per row; a single structure is one ``<obj>`` whose children are its fields; a field
    that repeats — several DNS servers, several uplinks — is a list. Disambiguated by the
    ``xsi:type``: only an ``ArrayOf…`` is a list, so a lone repeated field on an object is
    still a field, not mistaken for the whole object being a list.
    """
    text = (xml_text or "").strip()
    if not text:
        return None
    return _convert(ET.fromstring(text))


def _convert(element: ET.Element) -> Any:
    children = list(element)
    if not children:
        return (element.text or "").strip() or None
    if (element.get(_XSI_TYPE) or "").startswith("ArrayOf"):
        return [_convert(child) for child in children]
    out: dict[str, Any] = {}
    for child in children:
        name = child.tag.rsplit("}", 1)[-1]
        value = _convert(child)
        if name in out:
            if not isinstance(out[name], list):
                out[name] = [out[name]]
            out[name].append(value)
        else:
            out[name] = value
    return out


# ── discovery: what is under a namespace ─────────────────────────────────────
#
# A host shell is unusable if it only answers commands you already know. Real esxcli lists
# what is under a namespace when you stop short of a command, and it can describe itself
# over the same path: `esxcli esxcli command list` returns every command as
# ``{Namespace, Command, Description}``, the namespace a dotted path. The whole tree comes
# in one call, cached for the session, and the browse is derived from it — so `network`
# lists its child namespaces and `system syslog` lists both its children and its commands.


def command_tree(session, host) -> list[dict]:
    """Every esxcli command on the host, as the host describes itself. Cached per session."""
    cached = getattr(session, "_esxcli_tree", None)
    if cached is not None:
        return cached
    tree = run(session, host, ["esxcli", "command"], "list", [])
    tree = tree if isinstance(tree, list) else []
    with contextlib.suppress(Exception):  # a session that refuses the attribute still works
        session._esxcli_tree = tree
    return tree


def _parts(row: dict) -> list[str]:
    namespace = row.get("Namespace") or ""
    return namespace.split(".") if namespace else []


def is_command(tree: list[dict], tokens: list[str]) -> bool:
    """Whether these tokens name an exact esxcli command — a namespace path and a verb."""
    if len(tokens) < 2:
        return False
    namespace, command = ".".join(tokens[:-1]), tokens[-1]
    return any((row.get("Namespace") or "") == namespace
               and (row.get("Command") or "") == command for row in tree)


def is_namespace(tree: list[dict], prefix: list[str]) -> bool:
    """Whether anything lives under this namespace prefix. An empty prefix is the root."""
    depth = len(prefix)
    return any(_parts(row)[:depth] == prefix for row in tree)


def longest_known_prefix(tree: list[dict], prefix: list[str]) -> list[str]:
    """The deepest ancestor of ``prefix`` that names a real namespace — ``prefix`` itself
    when it is one, and shorter when a trailing token was a typo or a command."""
    while prefix and not is_namespace(tree, prefix):
        prefix = prefix[:-1]
    return prefix


def browse(tree: list[dict], prefix: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """What is directly under a namespace: ``(child namespaces, (command, description)…)``.

    Both sorted. A command sits at the prefix's own depth; anything deeper is a child
    namespace, named once by its next path segment.
    """
    depth = len(prefix)
    namespaces: list[str] = []
    commands: list[tuple[str, str]] = []
    seen: set[str] = set()
    for row in tree:
        parts = _parts(row)
        if parts[:depth] != prefix:
            continue
        if len(parts) == depth:
            commands.append((row.get("Command") or "", row.get("Description") or ""))
        elif parts[depth] not in seen:
            seen.add(parts[depth])
            namespaces.append(parts[depth])
    return sorted(namespaces), sorted(commands)
