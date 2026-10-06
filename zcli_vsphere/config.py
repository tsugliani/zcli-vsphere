"""Config: Pydantic models, a Fernet-encrypted store, and value precedence.

The store is a single encrypted file plus a key file beside it. That defends against a
leaked backup, a synced dotfiles repo, or someone reading over your shoulder — not
against an attacker who already has your UID. It is the deliberate trade for working
unattended over SSH with no passphrase prompt.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from platformdirs import user_cache_dir, user_config_dir
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .errors import UsageError
from .log import register_secret

# What `env rm` does, in the words both surfaces confirm with — see `ops.CONSEQUENCE`.
FORGET_ENV_CONSEQUENCE = "the saved connection only — the vCenter itself is untouched"

SyncMethod = Literal["auto", "stream", "cache"]

# Default template folder. $dc expands to the datacenter name so one default works on
# every vCenter without configuration.
DEFAULT_TEMPLATE_FOLDER = "/$dc/vm/zcli-templates"


class OvfProperty(BaseModel):
    """One property from an OVA descriptor, plus the value you chose for it."""

    key: str
    type: str = "string"
    label: str = ""
    description: str = ""
    user_configurable: bool = True
    # From the descriptor's `ValueMap` qualifier. A property with these is chosen from,
    # never typed into — which is the whole reason the form asks what type a property is.
    choices: list[str] = Field(default_factory=list)
    ova_default: str | None = None
    value: str | None = None  # None means "ask at deploy"

    @property
    def is_boolean(self) -> bool:
        return self.type.strip().lower() == "boolean"

    def as_vsphere(self, value: str | None) -> str:
        """One property's value in the spelling vCenter accepts.

        Booleans are the only type that needs saying. The OVF spec writes them
        `true`/`false` and that is what an OVA's own default reads as — and
        `CreateImportSpec` answers a lowercase one with *Invalid value 'false' specified
        for property guestinfo.zboxtui* and refuses the whole import. vCenter wants
        `True`/`False`. Found by running the sequence the website prints, on a template
        whose only boolean had an OVA default.
        """
        text = "" if value is None else str(value)
        if not self.is_boolean:
            return text
        return "True" if text.strip().lower() in ("true", "1", "yes", "on") else "False"

    @property
    def short_key(self) -> str:
        """``guestinfo.ipaddress`` -> ``ipaddress``. Appliance OVAs prefix everything,
        and typing the prefix on every --props is friction for no information."""
        return self.key.rsplit(".", 1)[-1]


class Template(BaseModel):
    name: str
    url: str
    description: str = ""
    size: int | None = None
    product: str | None = None
    vendor: str | None = None
    version: str | None = None
    disk_gb: float | None = None
    networks: list[str] = Field(default_factory=list)
    properties: list[OvfProperty] = Field(default_factory=list)
    single_vm: bool = True  # False -> a VirtualSystemCollection, imports as a vApp
    synced_to: list[str] = Field(default_factory=list)

    @property
    def is_local(self) -> bool:
        """Anything that is not fetched over HTTP is a file on this machine.

        This read `url.startswith("file://")`, and `template add` has always taken a plain
        path — `--url zbox-export-test.ova` is what the export prints as the next step. So
        a catalogued export was local to `ovf.fetch`, which reads a bare path happily, and
        remote to everything downstream: `template sync` handed the path to httpx and got
        *Request URL is missing an 'http://' or 'https://' protocol* before a byte moved.
        """
        from urllib.parse import urlparse

        return urlparse(self.url).scheme not in ("http", "https")

    @property
    def local_path(self) -> Path:
        """Where the OVA actually is, for a local one. Absolute, because a catalog entry
        outlives the directory it was typed in."""
        from urllib.parse import unquote, urlparse

        parsed = urlparse(self.url)
        return Path(unquote(parsed.path if parsed.scheme == "file" else self.url)
                    ).expanduser().resolve()


def split_host(raw: str) -> tuple[str, int | None]:
    """A pasted vCenter URL or ``host[:port]`` reduced to its bare FQDN/IP, plus the port
    if the string carried one.

    `https://vcsa.test.com:8443/ui` → `("vcsa.test.com", 8443)`; a bare `vcsa.test.com` is
    returned unchanged with no port. Case and IPv6 brackets are preserved — `urlparse`'s own
    `.hostname` would lower-case and unbracket, and the `url` property needs the brackets back.
    """
    from urllib.parse import urlparse

    candidate = raw if "://" in raw else "//" + raw
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return raw, None
    netloc = (parsed.netloc or "").rsplit("@", 1)[-1]  # drop any user:pass@
    if not netloc:
        return raw, None
    host = netloc[: netloc.index("]") + 1] if netloc.startswith("[") else netloc.split(":", 1)[0]
    try:
        port = parsed.port
    except ValueError:
        port = None
    return host or raw, port


class Environment(BaseModel):
    name: str
    host: str
    user: str
    password: str = ""
    port: int = 443
    insecure: bool = False
    datacenter: str | None = None
    template_folder: str | None = None
    sync_method: SyncMethod = "auto"
    api_version: str | None = None
    last_ok: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_host(cls, data):
        """Accept a pasted URL in the host field and keep only the FQDN/IP — the contract
        the website already states ("no scheme, no path"). A `:port` in the paste moves into
        `port`, but only when `port` is still the 443 default, so an explicit port is kept.
        Runs on both surfaces, since both build this model."""
        if not isinstance(data, dict):
            return data
        host = data.get("host")
        if not isinstance(host, str) or not host.strip():
            return data
        cleaned, parsed_port = split_host(host.strip())
        data = {**data, "host": cleaned}
        if parsed_port is not None and int(data.get("port") or 443) == 443:
            data["port"] = parsed_port
        return data

    @property
    def url(self) -> str:
        return f"https://{self.host}:{self.port}"


class Macro(BaseModel):
    """A saved `vm keys` sequence."""

    name: str
    items: list[str]
    description: str = ""


# The smallest events page worth offering. Named here because the model, the settings
# pane and the pane itself all have to agree about it, and three copies of a floor is two
# too many.
EVENT_PAGE_MIN = 100


class Settings(BaseModel):
    """How the TUI looks and what it hides. Reachable on F10.

    Icons are on by default because the audience for a vSphere TUI is running a terminal
    they chose; anyone on a font without them turns them off once and the app remembers.
    """

    icons: bool = True
    hide_agent_vms: bool = True

    # Whether this app takes the mouse at all. Off means it is never asked for: the driver
    # writes no tracking sequences, so the terminal keeps its own selection, its own
    # scrollback and its own middle-click paste — which is what somebody who turns this off
    # is actually after. Not a preference about clicking; a decision about who owns the
    # mouse, and the answer has to be one of the two.
    mouse: bool = True

    # Whether the console pane shows its links whole. Shortened by default because a
    # console URL is ~250 characters of host, one-shot ticket and query string, and the
    # middle of it is opaque — but a terminal that wraps cleanly, or an operator reading
    # the ticket itself, wants the whole thing.
    full_urls: bool = False

    # dark, light, or auto. Auto asks the terminal what colour it is painted — over ssh
    # the reply comes from the terminal the operator is sitting at, which is the only
    # place the answer actually is. Saved rather than detected every time once you have
    # chosen: a probe is a round trip to a terminal, and an operator who has said which
    # they want should not be asked again.
    theme: str = "auto"

    @field_validator("theme")
    @classmethod
    def _known_palette(cls, value: str) -> str:
        """A hand-edited config naming a palette that does not exist falls back to auto
        rather than raising: a colour is not worth refusing to start over."""
        return value if value in ("auto", "dark", "light") else "auto"

    # Which container types open by default in the explorer. Pools and vApps are left out:
    # they are units you open when you mean to, and the cluster above them already lists
    # every VM they hold. Everything else is the shape of the estate, and a tree that hides
    # the machines behind two more keystrokes is a tree you have to work to read.
    #
    # A list rather than a set because this is serialised to JSON, and sorted on the way in
    # so a hand-edited config cannot make the settings pane draw its rows in a new order
    # every time it is opened.
    tree_expanded: list[str] = Field(default_factory=lambda: ["cl", "dc", "vds", "f", "pod"])

    @field_validator("tree_expanded")
    @classmethod
    def _known_types(cls, value: list[str]) -> list[str]:
        """Drop anything that is not an expandable type, so a stale or hand-edited config
        cannot leave a name in here that no longer means anything."""
        from .objects import EXPANDABLE

        return sorted(set(value) & set(EXPANDABLE))

    # Which columns the Tasks view draws. Everything except the two that are only
    # sometimes wanted: `ended` is blank for anything still running, and `duration` is the
    # same information as the two timestamps for anyone reading them carefully — both are
    # on by default anyway, because the question a Tasks view is usually open to answer is
    # "how long did that take".
    #
    # A list rather than a set for the same reason `tree_expanded` is: it is serialised to
    # JSON, and the order it renders in comes from the view, not from here.
    task_columns: list[str] = Field(
        default_factory=lambda: ["task", "object", "progress", "state", "user",
                                 "started", "ended", "duration"])

    @field_validator("task_columns")
    @classmethod
    def _known_task_columns(cls, value: list[str]) -> list[str]:
        """Drop anything the view cannot draw, so a stale config cannot leave a name in
        here that means nothing — and cannot silently blank the table either.

        `took` was renamed to `duration`. Carried across rather than dropped: a saved
        setting is a choice somebody made, and silently removing their column because the
        code renamed it is the sort of thing that gets blamed on the vCenter.
        """
        from .tui.panes import TaskScreen

        known = {key for key, _header, _get in TaskScreen.COLUMNS}
        renamed = {"took": "duration"}
        wanted = [renamed.get(name, name) for name in value]
        return [name for name in wanted if name in known]

    # Bars are sized from the space they are drawn into by default, because the audience
    # ranges from a 80x24 serial console to a 240-column ultrawide and neither is served
    # by one number. Operators who want the picture identical everywhere — comparing two
    # terminals side by side, pasting output into a ticket — turn it off and pin a width.
    auto_bars: bool = True
    bar_width: int = 10

    # How many events the `v` pane reads to begin with. A hundred is the floor as well as
    # the default: forty was a screenful and a half, which sounds like enough and is not —
    # a login and its logout are two events, so an hour of somebody working through the
    # client is gone before anything interesting is on the screen. Smaller than this is
    # not a preference worth offering, so it is clamped rather than validated.
    event_page: int = EVENT_PAGE_MIN

    @field_validator("event_page")
    @classmethod
    def _at_least_a_hundred(cls, value: int) -> int:
        """Raise a saved forty rather than honour it.

        A config written before the floor existed still says 40, and silently keeping it
        would leave exactly the people who never touched the setting on the number that
        was reported as too small.
        """
        return max(EVENT_PAGE_MIN, int(value))

    # How long a cross-environment index is trusted before the tool says it is stale. It
    # never expires — a stale answer to "where is this VM" is still an answer, and the age
    # is shown beside it — this is only where "stale" starts. Fifteen minutes suits an
    # estate where things are renamed and moved by hand; raise it if yours is quieter.
    index_ttl_minutes: int = 15

    # What the F12 log viewer shows. It is a *display* threshold and nothing else: the
    # file sink always records DEBUG, so turning this up never costs you the record you
    # would have wanted afterwards. INFO by default because DEBUG on a busy screen is a
    # firehose of property-collector traffic, and the point of the viewer is to notice
    # something, not to read everything.
    log_level: str = "INFO"

    @field_validator("log_level")
    @classmethod
    def _known_level(cls, value: str) -> str:
        """A hand-edited config file must not be able to hide every line."""
        from .log import PANE_LEVELS

        return value if value in PANE_LEVELS else "INFO"

    @field_validator("bar_width")
    @classmethod
    def _clamp_bar_width(cls, value: int) -> int:
        """A hand-edited config file must not be able to draw a 900-cell bar."""
        from .theme import BAR_MAX, BAR_MIN

        return max(BAR_MIN, min(BAR_MAX, value))


class ProtectedEntry(BaseModel):
    """One object the operator has declared off-limits — see ``AGENTS.md`` §8b.

    Keyed by ``moref`` within a vCenter (the list it lives in is that vCenter's), because a
    moref is stable across a rename the way the OVF stamp of the appliance guard is. ``name``
    is display only, for the audit. An empty ``verbs`` blocks every impacting verb the type
    has (v1 block-all); ``read_only`` widens that to every mutation, including the additive
    ``on``/``mount``/``snapshot create`` block-all lets through.
    """

    moref: str
    type: str
    name: str
    verbs: list[str] = Field(default_factory=list)
    read_only: bool = False
    note: str = ""
    added: datetime = Field(default_factory=lambda: datetime.now(UTC))


class PassphraseMeta(BaseModel):
    """What re-derives the password key from the passphrase — never the key, never the
    passphrase. The scrypt parameters, the salt, and a verifier token (`Fernet(key).encrypt
    (b"ok")`) so a wrong passphrase is caught before it is used. Its presence on `Config` is
    the whole opt-in: absent means passwords are stored exactly as before, in the clear
    inside the outer Fernet blob, and nothing ever prompts."""

    salt: str
    n: int = 2**15
    r: int = 8
    p: int = 1
    check: str = ""


class GuestCredential(BaseModel):
    """A guest OS login remembered for one VM — the account guest operations run as.

    `password` follows the same contract as `Environment.password`: in the clear inside the
    outer Fernet blob unless a passphrase is set, sealed under it when one is, and re-sealed
    when the passphrase changes. `name` is the VM's name at the time, for an audit that
    does not want to connect; the key it is filed under is the moref.
    """

    user: str
    password: str = ""
    name: str = ""
    saved: str = ""


class Config(BaseModel):
    version: int = 1
    settings: Settings = Field(default_factory=Settings)
    default_env: str | None = None
    template_folder: str = DEFAULT_TEMPLATE_FOLDER
    environments: dict[str, Environment] = Field(default_factory=dict)
    templates: dict[str, Template] = Field(default_factory=dict)
    macros: dict[str, Macro] = Field(default_factory=dict)
    # Protected objects, one list per vCenter, held under its `instanceUuid` rather than an
    # environment name — so two aliases for one vCenter share it and two vCenters do not.
    # `vcenter_labels` remembers the last env name each uuid was reached through, so the
    # audit can name where an entry lives without connecting. See `AGENTS.md` §8b.
    protected: dict[str, list[ProtectedEntry]] = Field(default_factory=dict)
    vcenter_labels: dict[str, str] = Field(default_factory=dict)
    # Guest OS logins for `vm guest …`, filed the way `protected` is: vCenter `instanceUuid`,
    # then the VM's moref. Empty by default, so a store written before the field existed
    # loads unchanged.
    guest_credentials: dict[str, dict[str, GuestCredential]] = Field(default_factory=dict)
    # Opt-in password protection. None (the default) == passwords in the clear inside the
    # outer Fernet blob, as it has always been. Set, and each password is sealed under a
    # passphrase-derived key — see `seal_password`/`open_password` and `config passphrase`.
    passphrase: PassphraseMeta | None = None


# ── Paths ────────────────────────────────────────────────────────────────────


def config_dir() -> Path:
    override = os.environ.get("ZCLI_VSPHERE_CONFIG_DIR")
    path = Path(override) if override else Path(user_config_dir("zcli-vsphere"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_path() -> Path:
    return config_dir() / "config.enc"


def key_path() -> Path:
    return config_dir() / "key"


def cache_dir() -> Path:
    path = Path(os.environ.get("ZCLI_VSPHERE_CACHE_DIR") or user_cache_dir("zcli-vsphere")) / "ova"
    path.mkdir(parents=True, exist_ok=True)
    return path


# ── Encrypted store ──────────────────────────────────────────────────────────


def _fernet() -> Fernet:
    path = key_path()
    if not path.exists():
        path.write_bytes(Fernet.generate_key())
        path.chmod(0o600)
        return Fernet(path.read_bytes())

    # A key file that lost its 0600 is worth fixing silently rather than warning about
    # forever; the mode is the only protection this scheme offers. Best-effort: a key on a
    # read-only mount — the documented way to browse a shared config, `-v …/config:/config:ro`
    # — cannot be chmodded, and refusing to read it over a mode we could not tighten anyway
    # is worse than reading it as it is.
    if path.stat().st_mode & 0o077:
        with contextlib.suppress(OSError):
            path.chmod(0o600)
    return Fernet(path.read_bytes())


# ── Opt-in passphrase layer for passwords ─────────────────────────────────────
#
# The store above defends a leaked backup, but not someone who already has your UID — the
# key sits beside the data. This second lock covers the one thing that matters, the
# password, with a key derived from a passphrase and never written down. It is off unless
# `Config.passphrase` is set, and it is read lazily — only `resolve_env` (i.e. connecting)
# ever unlocks, so listing environments or printing paths never prompts.

_ENC_PREFIX = "zcli-enc:"
_passphrase_cache: str | None = None   # unlocked once per process, never persisted


def _derive_key(passphrase: str, meta: PassphraseMeta) -> bytes:
    """A Fernet key from the passphrase and the stored salt, via scrypt."""
    kdf = Scrypt(salt=base64.urlsafe_b64decode(meta.salt), length=32, n=meta.n, r=meta.r, p=meta.p)
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode()))


def _verify_passphrase(candidate: str, meta: PassphraseMeta) -> bool:
    try:
        Fernet(_derive_key(candidate, meta)).decrypt(meta.check.encode())
    except (InvalidToken, ValueError):
        return False
    return True


def _passphrase(cfg: Config) -> str:
    """The passphrase that unlocks this config's passwords: the env var, a value already
    unlocked in this process, or an interactive prompt — in that order. Never stored, and
    never asked for when stdin is not a terminal, so a script gets a clear error rather than
    a hang."""
    global _passphrase_cache
    meta = cfg.passphrase
    if meta is None:
        raise UsageError("no passphrase is set on this config")

    supplied = env_var("PASSPHRASE")
    if supplied is not None:
        if not _verify_passphrase(supplied, meta):
            raise UsageError("ZCLI_VSPHERE_PASSPHRASE does not match this config")
        _passphrase_cache = supplied
        return supplied

    if _passphrase_cache is not None and _verify_passphrase(_passphrase_cache, meta):
        return _passphrase_cache

    import getpass
    import sys

    if not sys.stdin.isatty():
        raise UsageError(
            "this config's passwords are passphrase-protected",
            detail="no ZCLI_VSPHERE_PASSPHRASE is set and stdin is not a terminal to ask on",
            hint="set ZCLI_VSPHERE_PASSPHRASE",
        )
    for _ in range(3):
        candidate = getpass.getpass("Config passphrase: ")
        if _verify_passphrase(candidate, meta):
            _passphrase_cache = candidate
            return candidate
        print("  wrong passphrase", file=sys.stderr)
    raise UsageError("wrong passphrase")


def _seal(plaintext: str, key: bytes) -> str:
    """The sealing itself, under a key already derived. A no-op on an empty or
    already-sealed value."""
    if not plaintext or plaintext.startswith(_ENC_PREFIX):
        return plaintext
    return _ENC_PREFIX + Fernet(key).encrypt(plaintext.encode()).decode()


def seal_password(plaintext: str, cfg: Config) -> str:
    """A password as it should be stored: sealed under the passphrase when one is set,
    otherwise unchanged. A no-op on an empty or already-sealed value."""
    if cfg.passphrase is None or not plaintext or plaintext.startswith(_ENC_PREFIX):
        return plaintext
    return _seal(plaintext, _derive_key(_passphrase(cfg), cfg.passphrase))


def open_password(stored: str, cfg: Config) -> str:
    """A stored password as plaintext. A sealed one is decrypted (prompting for the
    passphrase if needed); anything else — the common, unsealed case — is returned as-is,
    so this is safe on every environment whether or not a passphrase is in play."""
    if not stored.startswith(_ENC_PREFIX):
        return stored
    if cfg.passphrase is None:
        raise UsageError(
            "a stored password is sealed but the config has no passphrase metadata",
            hint="the config may be from a newer version, or partially restored",
        )
    key = _derive_key(_passphrase(cfg), cfg.passphrase)
    try:
        plaintext = Fernet(key).decrypt(stored[len(_ENC_PREFIX):].encode()).decode()
    except InvalidToken as exc:
        raise UsageError("cannot decrypt a stored password with this passphrase") from exc
    register_secret(plaintext)
    return plaintext


def _password_holders(cfg: Config) -> list[BaseModel]:
    """Every model in the store carrying a sealable `password`: the environments, and the
    guest logins. One list, so turning the passphrase on, changing it and removing it all
    walk the same fields — a holder missing from here is a password left under the old key
    the day the passphrase changes, which is the exact failure the layer exists to prevent."""
    holders: list[BaseModel] = list(cfg.environments.values())
    for per_vcenter in cfg.guest_credentials.values():
        holders.extend(per_vcenter.values())
    return holders


def set_passphrase(cfg: Config, passphrase: str) -> None:
    """Turn the layer on, or change it: mint a fresh salt and re-seal every stored password
    under the new key. Existing passwords are read first under whatever applies now, so an
    old passphrase in force is honoured and nothing is lost."""
    global _passphrase_cache
    holders = _password_holders(cfg)
    plains = [open_password(holder.password, cfg) for holder in holders]
    meta = PassphraseMeta(salt=base64.urlsafe_b64encode(os.urandom(16)).decode())
    key = _derive_key(passphrase, meta)
    meta.check = Fernet(key).encrypt(b"ok").decode()
    cfg.passphrase = meta
    _passphrase_cache = passphrase
    # Sealed under the key just derived, not through `seal_password`: that one asks
    # `_passphrase`, which reads `ZCLI_VSPHERE_PASSPHRASE` first — and during a *change* the
    # variable still holds the old passphrase, which no longer matches. `config passphrase
    # change` failed with "does not match this config" for exactly that reason.
    for holder, plain in zip(holders, plains, strict=True):
        holder.password = _seal(plain, key)


def remove_passphrase(cfg: Config) -> None:
    """Turn the layer off: decrypt every password back to plaintext and drop the metadata,
    returning the store to exactly its pre-passphrase shape."""
    global _passphrase_cache
    holders = _password_holders(cfg)
    plains = [open_password(holder.password, cfg) for holder in holders]
    cfg.passphrase = None
    _passphrase_cache = None
    for holder, plain in zip(holders, plains, strict=True):
        holder.password = plain


def guest_credential(cfg: Config, vc_uuid: str, moref: str) -> GuestCredential | None:
    """The guest login remembered for one VM, as stored — sealed if the store is."""
    return cfg.guest_credentials.get(vc_uuid, {}).get(moref)


def put_guest_credential(cfg: Config, vc_uuid: str, moref: str, *, user: str, password: str,
                         name: str = "", label: str = "") -> GuestCredential:
    """Remember a guest login for one VM, sealed when a passphrase is set. `label` is the
    environment name the vCenter was reached through, kept so an audit can say where the
    entry lives without connecting — the same bookkeeping `protected add` does."""
    from datetime import date

    entry = GuestCredential(user=user, password=seal_password(password, cfg), name=name,
                            saved=date.today().isoformat())
    cfg.guest_credentials.setdefault(vc_uuid, {})[moref] = entry
    if label:
        cfg.vcenter_labels[vc_uuid] = label
    return entry


def forget_guest_credential(cfg: Config, vc_uuid: str, moref: str) -> bool:
    """Drop one remembered guest login. `False` when there was none."""
    per_vcenter = cfg.guest_credentials.get(vc_uuid, {})
    if moref not in per_vcenter:
        return False
    del per_vcenter[moref]
    if not per_vcenter:
        cfg.guest_credentials.pop(vc_uuid, None)
    return True


def unsealed(env: Environment, cfg: Config, *, prompt: bool = True) -> Environment:
    """A stored environment as `connect` needs it: a copy with its password opened.

    `resolve_env` does this for the command line, and was the one place it happened — so
    every path that took an `Environment` straight out of `cfg.environments` and handed it
    to `connect` sent the sealed `zcli-enc:` token as the password the day a passphrase was
    set. The TUI's connection manager was three of those paths: switching environments,
    adding one to the tree, following a search hit into another vCenter.

    `prompt=False` is the TUI's reading: it cannot `getpass` under a full-screen app, so a
    sealed password whose passphrase is not to hand is refused with the two ways round it
    rather than asked for over the screen.
    """
    if not env.password.startswith(_ENC_PREFIX):
        return env
    if not prompt and not passphrase_ready(cfg):
        raise UsageError(
            "this config's passwords are passphrase-protected",
            detail=f"{env.name}'s password is sealed, and nothing has unlocked the passphrase "
                   "in this process",
            hint="set ZCLI_VSPHERE_PASSPHRASE, or connect from the command line once — it "
                 "asks, and the TUI started from that shell reuses the answer",
        )
    opened = env.model_copy()
    opened.password = open_password(env.password, cfg)
    register_secret(opened.password)
    return opened


def unlock(cfg: Config) -> None:
    """Prompt for and validate the passphrase now, so a command can fail on a wrong one
    before it starts changing anything. A no-op when no passphrase is set."""
    if cfg.passphrase is not None:
        _passphrase(cfg)


def passphrase_ready(cfg: Config) -> bool:
    """Whether a password can be sealed *without* an interactive prompt — true when no
    passphrase is set, or one is already to hand (the env var, or unlocked earlier this
    process). The TUI uses this: it cannot `getpass` under a running full-screen app, so it
    refuses to save rather than store a password in the clear when a passphrase is active."""
    if cfg.passphrase is None:
        return True
    supplied = env_var("PASSPHRASE")
    if supplied is not None:
        return _verify_passphrase(supplied, cfg.passphrase)
    return _passphrase_cache is not None and _verify_passphrase(_passphrase_cache, cfg.passphrase)


def put_environment(cfg: Config, env: Environment, *, original_name: str | None = None,
                    make_default: bool = False) -> None:
    """Add or update an environment, handling a rename cleanly.

    The entry always lands under its current name. When ``original_name`` differs — an edit
    that renamed it — the entry it was stored under before is removed rather than left behind
    as a duplicate, and the saved default follows the rename instead of being orphaned on a
    name that no longer exists. Environments are a dict keyed by name, so a rename is a new
    key, and nothing here was deleting the old one."""
    cfg.environments[env.name] = env
    if original_name and original_name != env.name:
        cfg.environments.pop(original_name, None)
        if cfg.default_env == original_name:
            cfg.default_env = env.name
    if make_default or not cfg.default_env:
        cfg.default_env = env.name


def settings() -> Settings:
    """The display settings, or the defaults if the store is missing or unreadable.

    Rendering must never be the thing that surfaces a broken config: the command that
    reads or writes it will report that properly, and a table with default-width bars is a
    better outcome here than a traceback.
    """
    try:
        return load().settings
    except Exception:  # noqa: BLE001 - see above
        return Settings()


def load() -> Config:
    path = config_path()
    if not path.exists():
        return Config()

    try:
        raw = _fernet().decrypt(path.read_bytes())
    except (InvalidToken, ValueError) as exc:
        raise UsageError(
            f"cannot decrypt {path}",
            detail="the key file does not match this config",
            hint=f"restore {key_path()}, or delete both to start over",
        ) from exc

    try:
        cfg = Config.model_validate_json(raw)
    except ValidationError as exc:
        raise UsageError(f"config file is not valid: {path}", detail=str(exc)) from exc

    for env in cfg.environments.values():
        register_secret(env.password)
    return cfg


def previous_path() -> Path:
    """Where `save` keeps the generation it replaced. `config path` prints it."""
    path = config_path()
    return path.with_suffix(path.suffix + ".prev")


def _refuse_a_test_writing_the_real_config(path: Path) -> None:
    """Stop a test helper from replacing somebody's actual environments.

    This happened. A helper that seeds a template catalog — `config.save(Config(templates=
    …))`, a *whole* new config — was imported from the test suite and run as a plain
    script, outside the fixture that points `ZCLI_VSPHERE_CONFIG_DIR` at a temporary
    directory. It wrote six registered vCenters, their credentials and the default
    environment out of existence in one call, and nothing anywhere said so.

    Under pytest a real config is never the intended target: the suite is hermetic by
    design and `tests/conftest.py` isolates every run. So the presence of pytest plus the
    absence of the isolation variable is not a state any correct run is in, and it is
    cheaper to refuse than to be right about which helper was careless.

    `ZCLI_VSPHERE_ALLOW_REAL_CONFIG=1` is the way out for the one case that wants it — a
    test *of* this guard, and anybody deliberately driving the real config from a test.
    """
    import sys

    if "pytest" not in sys.modules:
        return
    if os.environ.get("ZCLI_VSPHERE_CONFIG_DIR"):
        return
    if os.environ.get("ZCLI_VSPHERE_ALLOW_REAL_CONFIG"):
        return
    raise UsageError(
        f"refusing to write the real config from a test: {path}",
        detail="pytest is loaded and ZCLI_VSPHERE_CONFIG_DIR is not set, so this would "
               "replace the operator's own environments and templates",
        hint="run it under pytest (tests/conftest.py isolates the config), or set "
             "ZCLI_VSPHERE_CONFIG_DIR to a temporary directory",
    )


def save(cfg: Config) -> None:
    path = config_path()
    _refuse_a_test_writing_the_real_config(path)
    blob = _fernet().encrypt(cfg.model_dump_json(indent=None).encode())

    # The previous generation, kept. `save` takes a whole `Config`, so every caller is one
    # forgotten field away from deleting everything it did not mention — and the write
    # below is atomic, which means it is also atomically unrecoverable. One copy is not a
    # backup strategy; it is the difference between "restore it" and "reconstruct it from
    # log lines", which is the position this was written in.
    if path.exists():
        previous = previous_path()
        previous.write_bytes(path.read_bytes())
        previous.chmod(0o600)

    # Write-then-rename so an interrupted save cannot leave an unreadable config.
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(blob)
    tmp.chmod(0o600)
    tmp.replace(path)


# ── Value precedence: flag > environment variable > stored config ─────────────

ENV_PREFIX = "ZCLI_VSPHERE_"


def env_var(name: str) -> str | None:
    return os.environ.get(ENV_PREFIX + name.upper())


def resolve_env(cfg: Config, name: str | None = None, *, insecure: bool | None = None) -> Environment:
    """Pick the environment to talk to, applying precedence in one place.

    Also supports a fully ad-hoc environment from variables alone, with nothing
    registered — which is what CI wants.
    """
    # Named so a log can say which of the three won. "It connected to the wrong vCenter"
    # is otherwise a report nobody can act on.
    source = ("--env" if name else
              "ZCLI_VSPHERE_ENV" if env_var("ENV") else
              "saved default" if cfg.default_env else "nothing")
    chosen = name or env_var("ENV") or cfg.default_env

    if chosen and chosen in cfg.environments:
        env = cfg.environments[chosen].model_copy()
    elif env_var("HOST"):
        env = Environment(name=chosen or "env", host="", user="")
    elif chosen:
        raise UsageError(
            f"unknown environment: {chosen}",
            hint="zcli-vsphere env list",
        )
    else:
        raise UsageError(
            "no environment configured",
            hint="zcli-vsphere env add",
        )

    for field, var in (("host", "HOST"), ("user", "USER"), ("password", "PASSWORD")):
        value = env_var(var)
        if value:
            setattr(env, field, value)

    if port := env_var("PORT"):
        env.port = int(port)
    if (flag := env_var("INSECURE")) is not None:
        env.insecure = flag.lower() in ("1", "true", "yes", "on")
    if insecure is not None:
        env.insecure = insecure

    if not env.host or not env.user:
        raise UsageError(
            f"environment {env.name} is missing a host or user",
            hint="zcli-vsphere env edit " + env.name,
        )

    # Unlock a passphrase-sealed password here, the one place a connection env is built. A
    # value already supplied by ZCLI_VSPHERE_PASSWORD above is plaintext and passes through
    # untouched — so an override still means no prompt.
    env.password = open_password(env.password, cfg)
    register_secret(env.password)
    from .log import mod

    overrides = [v for v in ("HOST", "USER", "PASSWORD", "PORT", "INSECURE") if env_var(v)]
    mod("config").debug(
        f"env {env.name} from {source} · {env.user}@{env.host}:{env.port} "
        f"tls={'skip' if env.insecure else 'verify'}"
        + (f" · overridden by {'+'.join(overrides)}" if overrides else "")
    )
    return env


def template_folder_for(cfg: Config, env: Environment, datacenter: str) -> str:
    """Folder resolution: per-invocation flag is handled by the caller; here it is
    per-environment override, then the global default, with $dc expanded."""
    template = env.template_folder or cfg.template_folder
    return template.replace("$dc", datacenter)


def export_json(cfg: Config, *, redacted: bool = True) -> str:
    data = json.loads(cfg.model_dump_json())
    if redacted:
        for env in data.get("environments", {}).values():
            if env.get("password"):
                env["password"] = "***"
        for per_vcenter in data.get("guest_credentials", {}).values():
            for entry in per_vcenter.values():
                if entry.get("password"):
                    entry["password"] = "***"
        for tpl in data.get("templates", {}).values():
            for prop in tpl.get("properties", []):
                if "password" in prop["key"].lower() and prop.get("value"):
                    prop["value"] = "***"
    return json.dumps(data, indent=2)
