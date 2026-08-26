"""What `--json` says now, against what it said at the last release.

`svg_drift.py` answers that question for the pictures. This answers it for the payloads,
and the two are different kinds of question: a picture that changed is something a reader
will notice, and a payload that changed is something a *script* will notice — at three in
the morning, one release after the change, in somebody else's pipeline.

Three kinds of change, and only the first two are ever a failure:

* **a key that is gone** — every script reading it breaks, and nothing else in this suite
  looks for that;
* **a key whose type changed** — a number that became a string, a list that became an
  object: the reader does not break, it misbehaves, which is worse;
* **a value that changed** — ordinary. The estate is re-recorded from a lab that moves, so
  a VM count or a free-space figure differing between releases is the recording doing its
  job.

    uv run python tools/json_drift.py            # report against the last release
    uv run python tools/json_drift.py v0.3.1     # against a named one
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WHERE = "tests/__json__"


def _git(*args: str) -> str:
    return subprocess.run(("git", *args), cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout


def baseline_ref(explicit: str | None = None) -> str | None:
    """The release to compare against — the same answer `svg_drift` gives, for the same
    reasons, and asked of it rather than worked out twice."""
    sys.path.insert(0, str(ROOT / "tools"))
    import svg_drift

    return svg_drift.baseline_ref(explicit)


def payloads_at(ref: str) -> dict[str, object]:
    """Every recorded payload as it stood at `ref`. Empty when the directory did not exist
    yet, which is every release before this check was written."""
    try:
        listing = _git("ls-tree", "-r", "--name-only", ref, WHERE).split()
    except subprocess.CalledProcessError:
        return {}
    out: dict[str, object] = {}
    for path in listing:
        if not path.endswith(".json"):
            continue
        try:
            out[Path(path).stem] = json.loads(_git("show", f"{ref}:{path}"))
        except (subprocess.CalledProcessError, json.JSONDecodeError):
            continue
    return out


def payloads_now() -> dict[str, object]:
    return {p.stem: json.loads(p.read_text()) for p in sorted((ROOT / WHERE).glob("*.json"))}


def _walk(value: object, prefix: str = "") -> dict[str, str]:
    """Every leaf in a payload as `path -> type name`.

    A list is walked through its *first* element only: a listing of eighteen VMs has
    eighteen copies of one shape, and reporting a key eighteen times says no more than
    reporting it once. An empty list is a leaf, because it has no shape to describe.
    """
    if isinstance(value, dict):
        out: dict[str, str] = {}
        for key, item in value.items():
            out.update(_walk(item, f"{prefix}.{key}" if prefix else key))
        return out
    if isinstance(value, list):
        return _walk(value[0], f"{prefix}[]") if value else {prefix: "list"}
    return {prefix: type(value).__name__}


@dataclass
class Drift:
    ref: str | None = None
    added: list[str] = field(default_factory=list)      # payload:key
    removed: list[str] = field(default_factory=list)
    retyped: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)    # payloads whose values moved
    new_files: list[str] = field(default_factory=list)
    gone_files: list[str] = field(default_factory=list)

    @property
    def breaking(self) -> list[str]:
        """The two that break a reader rather than surprising one."""
        return self.removed + self.retyped


def compare(ref: str | None = None) -> Drift:
    where = baseline_ref(ref)
    drift = Drift(ref=where)
    if where is None:
        return drift

    before, now = payloads_at(where), payloads_now()
    drift.new_files = sorted(set(now) - set(before))
    drift.gone_files = sorted(set(before) - set(now))

    for name in sorted(set(before) & set(now)):
        was, is_ = _walk(before[name]), _walk(now[name])
        drift.removed += [f"{name}:{key}" for key in sorted(set(was) - set(is_))]
        drift.added += [f"{name}:{key}" for key in sorted(set(is_) - set(was))]
        drift.retyped += [
            f"{name}:{key}  {was[key]} → {is_[key]}"
            for key in sorted(set(was) & set(is_)) if was[key] != is_[key]
            # `None` is a value, not a type: a field that is null on this estate and a
            # string on the next one is the estate differing, not the contract.
            and "NoneType" not in (was[key], is_[key])
        ]
        if before[name] != now[name]:
            drift.changed.append(name)
    return drift


def summary_lines(drift: Drift) -> list[str]:
    if drift.ref is None:
        return ["json payloads: nothing to compare against"]
    head = f"json payloads: compared with {drift.ref}"
    if not (drift.breaking or drift.changed or drift.new_files or drift.gone_files):
        return [f"{head} — unchanged"]
    lines = [head]
    if drift.removed:
        lines.append(f"  ✗ {len(drift.removed)} key(s) gone: "
                     + ", ".join(drift.removed[:6]))
    if drift.retyped:
        lines.append(f"  ✗ {len(drift.retyped)} key(s) retyped: "
                     + "; ".join(drift.retyped[:4]))
    if drift.added:
        lines.append(f"  + {len(drift.added)} key(s) added: " + ", ".join(drift.added[:6]))
    if drift.new_files or drift.gone_files:
        lines.append(f"  · {len(drift.new_files)} payload(s) new, "
                     f"{len(drift.gone_files)} no longer recorded")
    if drift.changed:
        lines.append(f"  · {len(drift.changed)} payload(s) with different values "
                     "— the estate moves, and that is what a recording is for")
    return lines


if __name__ == "__main__":
    wanted = next((arg for arg in sys.argv[1:] if not arg.startswith("-")), None)
    found = compare(wanted)
    print("\n".join(summary_lines(found)))
    raise SystemExit(1 if found.breaking else 0)
