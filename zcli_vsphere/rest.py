"""The vSphere automation REST client, used for exactly one thing: tags.

Tags do not exist in the Web Services (SOAP) API, so they need a second authenticated
client. It is built lazily — a command that never mentions a tag never logs in twice.

Logging is deliberately asymmetric: **INFO records method, path, status and duration and
never a payload**; bodies appear only at DEBUG. That keeps ordinary `-v`-free output and
the always-on file sink safe to paste into an issue.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import Environment
from .errors import AuthFailed, ConnectionFailed, TaskFailed
from .log import mod, register_secret

log = mod("rest")

TIMEOUT = httpx.Timeout(15.0, read=60.0)


@dataclass
class Tag:
    id: str
    name: str
    category_id: str
    description: str = ""
    category_name: str = ""
    cardinality: str = "SINGLE"

    @property
    def label(self) -> str:
        """``env:prod`` — category and value, which is how an operator refers to a tag."""
        return f"{self.category_name}:{self.name}" if self.category_name else self.name


@dataclass
class Category:
    id: str
    name: str
    description: str = ""
    cardinality: str = "SINGLE"


@dataclass
class RestClient:
    """A thin wrapper: session token, request logging, and tag helpers."""

    env: Environment
    _client: httpx.Client | None = None
    _tag_cache: dict[str, Tag] = field(default_factory=dict)
    _category_cache: dict[str, Category] = field(default_factory=dict)
    _attached: dict[str, list[str]] | None = None  # moref -> [tag_id]

    # ── plumbing ─────────────────────────────────────────────────────────────
    def _open(self) -> httpx.Client:
        if self._client is not None:
            return self._client

        client = httpx.Client(
            base_url=f"https://{self.env.host}:{self.env.port}",
            verify=not self.env.insecure,
            timeout=TIMEOUT,
        )
        started = time.monotonic()
        try:
            response = client.post("/api/session", auth=(self.env.user, self.env.password))
        except httpx.HTTPError as exc:
            raise ConnectionFailed(f"{self.env.host}: REST API unreachable", detail=str(exc)) from exc

        self._log("POST", "/api/session", response.status_code, started)
        if response.status_code == 401:
            raise AuthFailed(
                f"{self.env.user} was rejected by the REST API",
                detail="tags need the same credentials as the SOAP API",
            )
        if response.status_code not in (200, 201):
            raise TaskFailed(
                "could not open a REST session",
                detail=f"HTTP {response.status_code} {response.text[:120]}",
            )

        token = response.json()
        register_secret(token)
        client.headers["vmware-api-session-id"] = token
        self._client = client
        return client

    def _log(self, method: str, path: str, status: int, started: float) -> None:
        elapsed = (time.monotonic() - started) * 1000
        message = f"{method:<5}{path} → {status} {elapsed:.0f}ms"
        # A non-2xx is worth seeing without -v; the body still stays at DEBUG.
        (log.warning if status >= 400 else log.info)(message)

    def request(self, method: str, path: str, *, json: Any = None,
                params: Any = None) -> tuple[int, Any, str]:
        """The unjudged form: status, decoded body, and the raw text.

        `call` below folds every 4xx into one sentence, which is the right answer for tags —
        there is nothing useful to say about a failed tag attach beyond that it failed. The
        data set endpoints are the opposite: vCenter answers them with a *typed* error
        (`UNSUPPORTED`, `UNAUTHORIZED`, `NOT_FOUND`) and a sentence naming the missing
        privilege or the unsupported hardware version, and the whole difference between a
        usable error and a shrug is keeping that structure instead of stringifying it into
        a `detail=`. So the transport lives here and the judgement lives in the caller.
        """
        client = self._open()
        started = time.monotonic()
        if json is not None:
            log.debug(f"req {path} {json}")
        response = client.request(method, path, json=json, params=params)
        self._log(method, path, response.status_code, started)

        if not response.content:
            return response.status_code, None, ""
        try:
            payload = response.json()
        except ValueError:
            return response.status_code, None, response.text
        log.debug(f"res {path} {str(payload)[:400]}")
        return response.status_code, payload, response.text

    def call(self, method: str, path: str, *, json: Any = None, params: Any = None) -> Any:
        status, payload, text = self.request(method, path, json=json, params=params)

        if status == 404:
            return None
        if status >= 400:
            raise TaskFailed(f"{method} {path} failed", detail=f"HTTP {status} {text[:160]}")
        return payload

    def close(self) -> None:
        if self._client is not None:
            self.call("DELETE", "/api/session")
            self._client.close()
            self._client = None

    # ── categories and tags ──────────────────────────────────────────────────
    def categories(self) -> dict[str, Category]:
        if self._category_cache:
            return self._category_cache
        for cid in self.call("GET", "/api/cis/tagging/category") or []:
            data = self.call("GET", f"/api/cis/tagging/category/{cid}")
            if data:
                self._category_cache[cid] = Category(
                    id=cid,
                    name=data.get("name", ""),
                    description=data.get("description", ""),
                    cardinality=data.get("cardinality", "SINGLE"),
                )
        return self._category_cache

    def tags(self) -> dict[str, Tag]:
        if self._tag_cache:
            return self._tag_cache
        categories = self.categories()
        for tid in self.call("GET", "/api/cis/tagging/tag") or []:
            data = self.call("GET", f"/api/cis/tagging/tag/{tid}")
            if not data:
                continue
            category = categories.get(data.get("category_id", ""))
            self._tag_cache[tid] = Tag(
                id=tid,
                name=data.get("name", ""),
                category_id=data.get("category_id", ""),
                description=data.get("description", ""),
                category_name=category.name if category else "",
                cardinality=category.cardinality if category else "SINGLE",
            )
        return self._tag_cache

    def find_tag(self, label: str) -> Tag:
        """Resolve ``env:prod``, or a bare tag name when it is unambiguous."""
        tags = self.tags()
        category, _, name = label.partition(":")

        if name:
            for tag in tags.values():
                if tag.category_name == category and tag.name == name:
                    return tag
            raise TaskFailed(
                f"no tag {label}",
                detail="known: " + ", ".join(sorted(t.label for t in tags.values())),
            )

        matches = [t for t in tags.values() if t.name == label]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise TaskFailed(
                f"no tag named {label}",
                detail="known: " + ", ".join(sorted(t.label for t in tags.values())),
            )
        raise TaskFailed(
            f"{label} exists in several categories",
            detail=", ".join(t.label for t in matches),
        )

    # ── associations ─────────────────────────────────────────────────────────
    def attached_map(self, morefs: list[str], kind: str = "VirtualMachine") -> dict[str, list[str]]:
        """moref -> tag ids, fetched in **one** batched call.

        Asking per object would be one round trip per VM; the batch endpoint keeps
        ``vm list --tag`` at a single extra call regardless of inventory size.
        """
        if self._attached is not None:
            return self._attached

        tag_ids = list(self.tags())
        result: dict[str, list[str]] = {ref: [] for ref in morefs}
        if not tag_ids:
            self._attached = result
            return result

        payload = self.call(
            "POST",
            "/api/cis/tagging/tag-association?action=list-attached-objects-on-tags",
            json={"tag_ids": tag_ids},
        )
        for entry in payload or []:
            tag_id = entry.get("tag_id")
            for obj in entry.get("object_ids") or []:
                if obj.get("type") != kind:
                    continue
                result.setdefault(obj.get("id", ""), []).append(tag_id)

        self._attached = result
        return result

    def attach(self, tag: Tag, moref: str, kind: str = "VirtualMachine") -> str:
        """Attach a tag. A single-cardinality category replaces rather than accumulates."""
        replaced = ""
        if tag.cardinality == "SINGLE":
            for existing_id in self.attached_map([moref], kind).get(moref, []):
                existing = self.tags().get(existing_id)
                if existing and existing.category_id == tag.category_id and existing.id != tag.id:
                    self.detach(existing, moref, kind)
                    replaced = existing.label

        self.call(
            "POST",
            f"/api/cis/tagging/tag-association/{tag.id}?action=attach",
            json={"object_id": {"type": kind, "id": moref}},
        )
        self._attached = None  # the map is stale now
        return f"replaced {replaced}" if replaced else "attached"

    def detach(self, tag: Tag, moref: str, kind: str = "VirtualMachine") -> str:
        self.call(
            "POST",
            f"/api/cis/tagging/tag-association/{tag.id}?action=detach",
            json={"object_id": {"type": kind, "id": moref}},
        )
        self._attached = None
        return "detached"

    def tags_for(self, moref: str, kind: str = "VirtualMachine") -> list[Tag]:
        ids = self.attached_map([moref], kind).get(moref, [])
        return [self.tags()[i] for i in ids if i in self.tags()]

    def objects_for(self, tag: Tag, kind: str = "VirtualMachine") -> list[str]:
        payload = self.call(
            "POST",
            f"/api/cis/tagging/tag-association/{tag.id}?action=list-attached-objects",
        )
        return [o.get("id", "") for o in (payload or []) if o.get("type") == kind]

    # ── creation, for the live test suite ────────────────────────────────────
    # The modern /api/ endpoints take the create fields at the **top level**. The
    # create_spec wrapper belongs to the older /rest/com/vmware/... surface and is rejected
    # here with UNEXPECTED_INPUT — verified against 8.0.3.
    def create_category(self, name: str, *, cardinality: str = "SINGLE",
                        types: list[str] | None = None) -> str:
        payload = self.call(
            "POST",
            "/api/cis/tagging/category",
            json={
                "name": name,
                "description": "",
                "cardinality": cardinality,
                "associable_types": types or ["VirtualMachine"],
            },
        )
        self._category_cache.clear()
        return payload if isinstance(payload, str) else (payload or {}).get("value", "")

    def create_tag(self, name: str, category_id: str, description: str = "") -> str:
        payload = self.call(
            "POST",
            "/api/cis/tagging/tag",
            json={"name": name, "description": description, "category_id": category_id},
        )
        self._tag_cache.clear()
        return payload if isinstance(payload, str) else (payload or {}).get("value", "")

    def delete_tag(self, tag_id: str) -> None:
        self.call("DELETE", f"/api/cis/tagging/tag/{tag_id}")
        self._tag_cache.clear()
        self._attached = None

    def delete_category(self, category_id: str) -> None:
        self.call("DELETE", f"/api/cis/tagging/category/{category_id}")
        self._category_cache.clear()


def client_for(session) -> RestClient:
    """One REST client per SOAP session, created on first use."""
    existing = getattr(session, "_rest", None)
    if existing is None:
        existing = RestClient(env=session.env)
        session._rest = existing
    return existing
