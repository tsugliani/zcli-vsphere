"""A host's advanced settings — the thousand-odd tunables behind `esxcli system settings`.

Two lists, joined. `config.option` is what each key *is* right now; `config.optionDef` is
what each key *may* be — its type, its default, its range or its choices, and a sentence
saying what it does. Neither is useful alone: the values are untyped strings and numbers
with no way to tell 60 from the default 60, and the definitions describe a host's
capabilities rather than its state. Joined, a row can say `Misc.HeartbeatTimeout 90 ·
default 5`, and that is the whole reason to read them.

Both arrive inside `host.config`, which the host page already reads whole, so a page that
shows them costs nothing it was not already paying.

**There is no `add` and no `rm`, and neither is an omission.** The catalogue is fixed by
the ESXi build: `UpdateOptions` against a key the host does not declare is refused, and
there is no call that removes one. A setting is read or it is written, which is why the
verbs here are `list`, `get` and `set`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import UsageError
from .log import mod

log = mod("settings")

# The five shapes vSphere declares, named as this tool names them. `choice` is the one
# that behaves differently everywhere below: its permitted values are strings in
# `choiceInfo` and it declares no default at all.
KINDS = ("bool", "int", "long", "string", "choice")

# Per-logger syslog settings declare a default of 0 meaning *take the global one* — so
# every logger on every host reads as changed, 212 rows of it, and the fifteen settings
# somebody actually changed are somewhere in the middle. This is the one family where the
# declared default is not a value the setting ever holds, and it is named here rather than
# guessed at: a rule like "ignore a default of zero" would hide real changes everywhere
# else.
INHERITED = ("Syslog.loggers.",)


@dataclass(frozen=True)
class Setting:
    """One advanced setting: what it is, what it may be, and what it was meant to be."""

    key: str
    value: bool | int | str
    # `None` where vSphere declares no default — every `choice`, and the ninety-odd keys
    # the host carries without a definition. Unknown is not the same as "same as now",
    # and a row that cannot say whether it was changed says so rather than guessing.
    default: bool | int | str | None = None
    kind: str = "string"
    minimum: int | None = None
    maximum: int | None = None
    choices: tuple[str, ...] = ()
    label: str = ""
    summary: str = ""

    @property
    def changed(self) -> bool:
        """Does this differ from the default the host declares for it?"""
        if self.default is None or self.key.startswith(INHERITED):
            return False
        return self.value != self.default

    @property
    def range_text(self) -> str:
        """`10-600`, `on | off`, or the empty string when anything goes.

        A hyphen and not an en dash. The glyph set in `design/README.md` is what the
        website's embedded font is subset to, and a character outside it is a box on the
        page — which is how this came to be written down: `10 – 600` failed the font guard
        before it reached anybody's screen.
        """
        if self.choices:
            return " | ".join(self.choices)
        if self.kind == "bool":
            return "true | false"
        if self.minimum is None and self.maximum is None:
            return ""
        return f"{self.minimum}-{self.maximum}"

    def as_json(self) -> dict:
        """The payload shape. Values keep their own type — a number is a number."""
        return {
            "key": self.key,
            "value": self.value,
            "default": self.default,
            "changed": self.changed,
            "type": self.kind,
            "min": self.minimum,
            "max": self.maximum,
            "choices": list(self.choices) or None,
            "label": self.label or None,
            "summary": self.summary or None,
        }


def _kind_of(option_type, value) -> str:
    """This tool's name for a vSphere option type.

    By the class's own name rather than by `isinstance`: the fixture serves recorded rows
    that never went through pyVmomi, and a check that only works against live objects is a
    check the unit tests cannot run.
    """
    name = type(option_type).__name__.rsplit(".", 1)[-1]
    for kind in KINDS:
        if name.lower().startswith(kind):
            return kind
    # No definition at all — ninety-odd keys on a 9.x host. The value is the only evidence
    # of what the setting is, and it is enough to parse a new one against.
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "long"
    return "string"


def _describe(option_def, value) -> dict:
    """The fields a `Setting` takes from one `OptionDef`, or the defaults when there is none."""
    if option_def is None:
        return {"kind": _kind_of(None, value)}
    option_type = getattr(option_def, "optionType", None)
    kind = _kind_of(option_type, value)
    choices = tuple(str(choice.key) for choice in (getattr(option_type, "choiceInfo", None) or []))
    return {
        "kind": kind,
        # A `ChoiceOption` carries no `defaultValue` — not None, the attribute is absent —
        # so this is a `getattr` with a fallback rather than an access.
        "default": getattr(option_type, "defaultValue", None),
        "minimum": getattr(option_type, "min", None),
        "maximum": getattr(option_type, "max", None),
        "choices": choices,
        "label": (getattr(option_def, "label", "") or "").strip(),
        "summary": (getattr(option_def, "summary", "") or "").strip(),
    }


def of(config) -> list[Setting]:
    """Every advanced setting on a host, from its `HostConfigInfo`.

    Takes the config rather than the host so the caller decides what a read costs:
    `host.config` is one round trip returning everything, and the host page has already
    made it by the time this is called.
    """
    definitions = {item.key: item for item in (getattr(config, "optionDef", None) or [])}
    out = []
    for option in getattr(config, "option", None) or []:
        out.append(Setting(key=option.key, value=option.value,
                           **_describe(definitions.get(option.key), option.value)))
    return sorted(out, key=lambda item: item.key.lower())


def read(session, host, *, fresh: bool = False) -> list[Setting]:
    """A host's settings, from the object.

    `fresh` re-reads through the option manager rather than through the cached config,
    which is what a `set` needs to confirm what it did: `host.config` is a snapshot and
    reading it twice in one command hands back the first answer.
    """
    from . import telemetry

    if fresh:
        with telemetry.span("settings.query"):
            manager = host.configManager.advancedOption
            definitions = {item.key: item for item in (manager.supportedOption or [])}
            return sorted(
                (Setting(key=option.key, value=option.value,
                         **_describe(definitions.get(option.key), option.value))
                 for option in (manager.setting or [])),
                key=lambda item: item.key.lower())
    with telemetry.span("settings.config"):
        return of(host.config)


def matching(rows: list[Setting], pattern: str | None) -> list[Setting]:
    """The rows whose key matches any of the comma-separated terms, case-insensitively.

    A bare word is a substring — `zcli-vsphere host settings list esxi11 --filter mem` is
    what somebody types — and anything carrying a glob character is a glob, so `Mem.*` and
    `*.ShareScan*` mean what they look like. Several terms separated by commas are a union:
    `--filter "Mem.ShareForceSalting, Mem.AllocGuestLargePage"` lists both keys, in the
    host's own order rather than the order they were asked for — a comma is safe to split
    on because a setting key never contains one.
    """
    if not pattern:
        return rows
    import fnmatch

    terms = [term.strip().lower() for term in pattern.split(",") if term.strip()]
    if not terms:
        return rows

    def hit(key: str) -> bool:
        return any(fnmatch.fnmatch(key, term) if any(c in term for c in "*?[")
                   else term in key
                   for term in terms)

    return [row for row in rows if hit(row.key.lower())]


def one(rows: list[Setting], key: str) -> Setting:
    """Exactly one setting, by key, case-insensitively — or a refusal that helps.

    The keys are dotted, long and case-sensitive on the host, and nobody types
    `Mem.ShareForceSalting` correctly from memory. A miss is answered with what was close,
    because "no such setting" against a list of thirteen hundred is a dead end.
    """
    wanted = key.lower()
    for row in rows:
        if row.key.lower() == wanted:
            return row
    near = [row.key for row in matching(rows, key)][:8]
    raise UsageError(
        f"no advanced setting called {key!r} on this host",
        detail=("did you mean: " + ", ".join(near)) if near else None,
        hint="zcli-vsphere host settings list <host> --filter <word>",
    )


def parse(setting: Setting, text: str):
    """The typed value a host will accept, from what was typed on the command line.

    Every value crosses as a string and vCenter is strict about which type it gets: a
    `long` option handed the string `"60"` is refused with `InvalidArgument` and nothing
    saying which argument, which is a bad afternoon. The type is known here, so the
    conversion happens here, and so does the range check — refusing `700` against a
    maximum of 600 locally is one round trip saved and a message that names the range.
    """
    raw = text.strip()
    if setting.kind == "bool":
        if raw.lower() in ("true", "yes", "on", "1"):
            return True
        if raw.lower() in ("false", "no", "off", "0"):
            return False
        raise UsageError(f"{setting.key} takes true or false, not {text!r}",
                         hint="true · false · on · off · 1 · 0")
    if setting.kind in ("int", "long"):
        try:
            number = int(raw, 0)
        except ValueError:
            raise UsageError(f"{setting.key} takes a number, not {text!r}",
                             detail=f"range {setting.range_text}" if setting.range_text
                             else None) from None
        if setting.minimum is not None and number < setting.minimum:
            raise UsageError(f"{number} is below {setting.key}'s minimum of {setting.minimum}",
                             hint=f"range {setting.range_text}")
        if setting.maximum is not None and number > setting.maximum:
            raise UsageError(f"{number} is above {setting.key}'s maximum of {setting.maximum}",
                             hint=f"range {setting.range_text}")
        return number
    if setting.choices and raw not in setting.choices:
        raise UsageError(f"{raw!r} is not one of {setting.key}'s values",
                         hint=" | ".join(setting.choices))
    return raw


def write(session, host, setting: Setting, value) -> None:
    """Set one advanced setting on one host.

    `UpdateOptions` takes a list and applies it whole, and this deliberately sends one:
    a batch that fails says which key it disliked in a fault the operator has to decode,
    and there is no way to tell which of the others were applied first.

    The typed value matters. `vim.option.OptionValue(key=…, value=…)` carries whatever
    Python type it is given straight into the SOAP body, so an int must arrive as an int —
    `parse` is what guarantees that, and calling this with a raw string is how you get an
    `InvalidType` naming nothing.
    """
    from pyVmomi import vim

    log.info(f"{getattr(host, 'name', '?')}: {setting.key} = {value!r} (was {setting.value!r})")
    host.configManager.advancedOption.UpdateOptions(
        changedValue=[vim.option.OptionValue(key=setting.key, value=value)])


@dataclass
class Summary:
    """What a listing counted, for the line under it."""

    shown: int = 0
    total: int = 0
    changed: int = 0
    families: set = field(default_factory=set)


def summarise(shown: list[Setting], total: int) -> Summary:
    """Counts for the tail of a listing — what was shown, of how many, and how many differ."""
    return Summary(
        shown=len(shown),
        total=total,
        changed=sum(1 for row in shown if row.changed),
        families={row.key.split(".", 1)[0] for row in shown},
    )


__all__ = ["INHERITED", "KINDS", "Setting", "Summary", "matching", "of", "one", "parse",
           "read", "summarise", "write"]
