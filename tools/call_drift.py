"""What every command costs now, against what it cost at the last release.

`svg_drift.py` answers for the pictures and `json_drift.py` for the payloads; this
answers for the *questions* — the counts `tools/call_shots.py` records against the
deterministic estate. Two kinds of change, read differently:

* **a command that asks more** — a regression in the making: on a live vCenter every
  extra question is wire, and nothing else in the suite was watching for it. The budget
  test fails on these unless the rise is declared with a reason.
* **a command that asks less** — ordinary work, usually the point of the change; the
  committed diff is the review.

    uv run python tools/call_drift.py            # report against the last release
    uv run python tools/call_drift.py v0.3.10    # against a named one
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WHERE = "tests/__calls__/calls.json"


def _git(*args: str) -> str:
    return subprocess.run(("git", *args), cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout


def baseline_ref(explicit: str | None = None) -> str | None:
    """The release to compare against — the same answer `svg_drift` gives, for the same
    reasons, and asked of it rather than worked out twice."""
    sys.path.insert(0, str(ROOT / "tools"))
    import svg_drift

    return svg_drift.baseline_ref(explicit)


def questions(counts: dict) -> int:
    """One number for one command: every request the funnels saw."""
    return (sum(counts.get("cached", {}).values()) + counts.get("collect", 0)
            + counts.get("collect_for", 0) + counts.get("prefetch", 0))


def budget_at(ref: str) -> dict[str, dict]:
    """The committed budget as it stood at `ref` — empty when the file did not exist yet,
    which is every release before this check was written."""
    try:
        return json.loads(_git("show", f"{ref}:{WHERE}"))
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return {}


@dataclass
class Drift:
    baseline: str | None = None
    recorded_at_baseline: bool = True
    rose: dict[str, tuple[int, int]] = field(default_factory=dict)   # name: (was, is)
    fell: dict[str, tuple[int, int]] = field(default_factory=dict)
    arrived: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)


def compare(explicit: str | None = None) -> Drift:
    ref = baseline_ref(explicit)
    drift = Drift(baseline=ref)
    if ref is None:
        return drift
    then = {name: questions(counts) for name, counts in budget_at(ref).items()}
    path = ROOT / WHERE
    now = ({name: questions(counts)
            for name, counts in json.loads(path.read_text()).items()}
           if path.exists() else {})
    if not then:
        # Every release before the recorder existed. Saying "unchanged" here would be
        # claiming a comparison that never happened.
        drift.recorded_at_baseline = False
        return drift
    for name in sorted(set(then) | set(now)):
        was, is_ = then.get(name), now.get(name)
        if was is None:
            drift.arrived.append(name)
        elif is_ is None:
            drift.gone.append(name)
        elif is_ > was:
            drift.rose[name] = (was, is_)
        elif is_ < was:
            drift.fell[name] = (was, is_)
    return drift


def summary_lines(drift: Drift) -> list[str]:
    if drift.baseline is None:
        return ["call budget: no release to compare against"]
    if not drift.recorded_at_baseline:
        return [f"call budget: not yet recorded at {drift.baseline} — "
                f"first comparison at the next release"]
    if not (drift.rose or drift.fell or drift.arrived or drift.gone):
        return [f"call budget: compared with {drift.baseline} — unchanged"]
    lines = [f"call budget: changed since {drift.baseline}"]
    for name, (was, is_) in drift.rose.items():
        lines.append(f"  {name} asks more: {was} → {is_} questions")
    for name, (was, is_) in drift.fell.items():
        lines.append(f"  {name} asks less: {was} → {is_}")
    if drift.arrived:
        lines.append(f"  newly recorded: {', '.join(drift.arrived)}")
    if drift.gone:
        lines.append(f"  no longer recorded: {', '.join(drift.gone)}")
    return lines


if __name__ == "__main__":
    result = compare(sys.argv[1] if len(sys.argv) > 1 else None)
    print("\n".join(summary_lines(result)))
    raise SystemExit(1 if result.rose else 0)
