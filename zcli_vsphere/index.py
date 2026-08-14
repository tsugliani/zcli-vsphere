"""A small on-disk index per environment, so one search can cross four vCenters.

Ctrl+K searches the vCenter you are connected to. The question it cannot answer is the
one an operator with several environments asks most: *where is this VM?* Answering it live
would mean logging into every registered environment on every keystroke, which is four
handshakes and several seconds before the first letter has finished being typed.

So each environment keeps an index of what it holds — name, path, type, moref, and the
addresses a search matches on — written once and read from disk afterwards. What is
indexed is deliberately the part of an inventory that barely moves: a VM's name and folder
change when somebody renames or moves it, which is rare, and the index says how old it is
so a stale answer is visible rather than silent.

Three rules keep it honest:

* **The connected environment is never served from the index.** It is live, it is already
  cached in the session, and an operator looking at a screen expects it to be true.
* **Nothing is fetched behind your back.** An environment with no index is listed as
  unindexed, not connected to. Refreshing is something you ask for.
* **No secrets.** Names, paths and morefs only — the same things already on screen. The
  files sit beside the config with the same permissions and can be deleted at any time.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from .log import mod

log = mod("index")

# What a row contributes to the index. Not the whole row: a VM row carries fifty
# properties and the index needs the five a search matches or displays.
FIELDS = ("name", "path", "moref", "tag")
EXTRA = ("guest.hostName", "guest.ipAddress")


@dataclass
class Index:
    """One environment's inventory, as it was when it was written."""

    env: str
    written: float = 0.0
    rows: list = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.rows is None:
            self.rows = []

    @property
    def age(self) -> float:
        return max(0.0, time.time() - self.written)

    def fresh(self, ttl: float) -> bool:
        return bool(self.written) and self.age <= ttl

    def age_text(self) -> str:
        seconds = int(self.age)
        if seconds < 90:
            return f"{seconds}s ago"
        if seconds < 5400:
            return f"{seconds // 60}m ago"
        if seconds < 172800:
            return f"{seconds // 3600}h ago"
        return f"{seconds // 86400}d ago"


def directory() -> Path:
    from .config import config_dir

    return config_dir() / "index"


def path_for(env: str) -> Path:
    # One file per environment, named after it: a name that is not a filename is not a
    # name this tool ever accepted for an environment.
    return directory() / f"{env}.json"


def load(env: str) -> Index:
    file = path_for(env)
    try:
        data = json.loads(file.read_text())
    except FileNotFoundError:
        return Index(env=env)
    except Exception as exc:  # noqa: BLE001 - a corrupt index is a cache miss, not an error
        log.debug(f"index for {env} unreadable: {exc}")
        return Index(env=env)
    return Index(env=env, written=data.get("written", 0.0), rows=data.get("rows", []))


def save(env: str, rows: list[dict]) -> Index:
    directory().mkdir(parents=True, exist_ok=True)
    index = Index(env=env, written=time.time(), rows=rows)
    file = path_for(env)
    # Written whole and moved into place: a search reading a half-written index would see
    # a truncated inventory and report that an object does not exist.
    temporary = file.with_suffix(".tmp")
    temporary.write_text(json.dumps({"written": index.written, "rows": rows}))
    temporary.replace(file)
    file.chmod(0o600)
    return index


def build(session) -> list[dict]:
    """The indexable part of a connected environment's inventory.

    Reads what the session has already collected wherever it can: opening the palette
    after a list view costs nothing, and this costs the same.
    """
    from . import inventory
    from .objects import TYPES

    rows = []
    for tag in TYPES:
        try:
            found = inventory.rows_for(session, tag)
        except Exception:  # noqa: BLE001 - a type this account cannot see is not an error
            continue
        for row in found:
            entry = {key: row.get(key) for key in FIELDS if row.get(key)}
            for key in EXTRA:
                value = row.get(key)
                if isinstance(value, str) and value:
                    entry[key] = value
            if entry.get("name"):
                rows.append(entry)
    return rows


def refresh(session, env: str) -> Index:
    return save(env, build(session))


def search(index: Index, needle: str, tags=None) -> list[dict]:
    """Rows whose name — or hostname, or address — contains the needle.

    The same rule the live search follows: names, not paths. A path match makes `vm`
    select every object in a datacenter that has a /vm folder.
    """
    needle = (needle or "").strip().lower()
    if not needle:
        return []
    out = []
    for row in index.rows:
        if tags and row.get("tag") not in tags:
            continue
        if any(needle in str(row.get(key, "")).lower() for key in ("name", *EXTRA)):
            out.append(row)
    return out


def everywhere(needle: str, *, exclude: str = "", tags=None,
               only: list[str] | None = None) -> tuple[list, list[str]]:
    """``(hits, environments with no index)`` across every registered environment.

    Hits carry the environment they came from and how old that index is, because an answer
    from a two-day-old index is worth having and worth knowing about.

    `only` narrows it to named environments — what the CLI's search falls back to for the
    ones that would not answer live, where the rest have already been searched properly.
    """
    from .config import load as load_config

    hits: list[dict] = []
    unindexed: list[str] = []
    for name in load_config().environments:
        if name == exclude or (only is not None and name not in only):
            continue
        index = load(name)
        if not index.written:
            unindexed.append(name)
            continue
        for row in search(index, needle, tags):
            hits.append({**row, "_env": name, "_age": index.age_text()})
    return hits, unindexed
