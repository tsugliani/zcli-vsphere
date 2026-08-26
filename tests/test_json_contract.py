"""`--json` is a contract, and these are the two halves of holding it.

The payloads in `tests/__json__/` are what every read-only command prints for the estate in
this repository. They are committed, which is the point: a change to a payload arrives in a
review as a diff rather than in a pipeline as an exception.

* **stale** — regenerate and compare. A change to the output rewrites the files, so nothing
  can move without being seen.
* **breaking** — compare against the last release. A key that vanished or changed type
  fails; a value that moved does not, because the estate is re-recorded from a lab that
  moves and that is what a recording is for.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


def test_every_recorded_payload_is_current():
    """The committed `--json` is what the tool prints today.

    Fails the way the README's pictures do — by naming the command that fixes it — because
    a stale payload is a stale claim about a contract rather than a broken one.
    """
    import json_shots

    stale = []
    for name, argv in json_shots.SHOTS:
        path = json_shots.OUT / f"{name}.json"
        assert path.exists(), (
            f"{name} has never been recorded — run: uv run python tools/json_shots.py")
        if path.read_text() != json_shots.written(name, json_shots.payload(argv)):
            stale.append(name)

    recorded = {f"{name}.json" for name, _argv in json_shots.SHOTS}
    extra = sorted(p.stem for p in json_shots.OUT.glob("*.json")
                   if p.name not in recorded)
    assert not stale, ("these payloads have changed and the recording has not: "
                       f"{stale} — run: uv run python tools/json_shots.py")
    assert not extra, f"payloads recorded for commands that are gone: {extra}"


def test_no_key_has_vanished_or_changed_type_since_the_last_release():
    """The half that is about *versions*, which is the half nothing else asked.

    A renamed key, a dropped field, a number that became a string: none of those fail a
    schema test — there is no schema — and none of them fail a test that compares the CLI
    with the pane, because both surfaces change together. They fail here, against the
    payloads as they stood at the last tag.

    Skipped where there is no baseline to read: a shallow clone, or a checkout with no
    tags. `svg_drift` answers the same question the same way.
    """
    import json_drift

    drift = json_drift.compare()
    if drift.ref is None:
        pytest.skip("no release to compare against")

    assert not drift.removed, (
        "these keys were in the last release's payload and are gone — a script reading "
        f"one of them breaks on upgrade: {drift.removed}")
    assert not drift.retyped, (
        "these keys changed type, which a reader does not notice until it misbehaves: "
        f"{drift.retyped}")


def test_a_payload_carries_both_identifiers_and_machine_values():
    """What `--json` promises everywhere, checked over every recorded listing rather than
    on one command somebody remembered.

    A name is not unique in vSphere, so a payload that carries only one is a payload a
    script cannot act on twice. And the values are the machine's: `poweredOn`, not a glyph
    and not the word the table draws.
    """
    import json

    import json_shots

    from zcli_vsphere.objects import TYPES

    for name, _argv in json_shots.SHOTS:
        data = json.loads((json_shots.OUT / f"{name}.json").read_text())
        rows = data if isinstance(data, list) else [data]
        for row in rows:
            # An inventory row, which is the shape this promise is about. An alarm carries
            # a `type` too and is not one — it is an event on an object, with the object
            # named beside it — and `ls`, `related` and the trees have shapes of their own.
            if not isinstance(row, dict) or row.get("type") not in TYPES:
                continue
            assert row.get("moref"), f"{name}: a row with no moref"
            assert row.get("path"), f"{name}: a row with no path"
            for key, value in row.items():
                # `sections` is deliberately not held to this: it is the detail *page* as
                # data, and the page draws bars. Whether that is the right contract is a
                # separate argument — what matters here is that it cannot change without
                # the drift check saying so.
                if key == "sections":
                    continue
                assert "●" not in str(value) and "░" not in str(value), (
                    f"{name}.{key} carries a drawing rather than a value: {value!r}")
