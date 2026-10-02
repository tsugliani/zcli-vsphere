"""Every command's `--json`, recorded against the estate in the repository.

The pictures have had this since 0.3.0: a committed copy of what the tool draws, compared
against the last release on every run, so a change to the output is something a reviewer
sees rather than something a reader discovers. `--json` had nothing of the kind — and it is
the surface most likely to be depended on and least likely to be looked at, because the
person relying on it is a script.

What holds the payloads today asserts *shape*: that the CLI and the pane emit the same
thing for one object, that every field the website documents exists, that keys come from
the columns rather than being typed. None of that notices a key that was renamed, a field
that stopped being emitted, a number that became a string, or a list that became an object.
Those reach a pipeline one release later.

So: run every read-only command that takes `--json` against `DemoSession` — the recorded
estate, no vCenter, deterministic — and write each payload to `tests/__json__/`. The files
are committed. `tests/test_json_contract.py` regenerates them and fails when they are stale,
which is what makes the diff appear in a review; `tools/json_drift.py` reads them at the
last release and says what changed.

    uv run python tools/json_shots.py            # rewrite the payloads
    uv run python tools/json_shots.py --check     # say what is stale, write nothing
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "__json__"

# Reads only, and every one of them takes `--json`. A command that *acts* is not here for
# the reason it is not in the captures either: recording it would mean running it.
#
# `env`, `doctor` and `config show` are absent for a different reason — they answer about
# the machine the recorder runs on rather than about the estate, so their payload is not
# reproducible anywhere else.
#
# `host esxcli` is absent for the reason `host ssh` is: an esxcli call is a live round trip
# to a host, dispatched through a ManagedMethodExecuter the recorded estate has no handler
# for. Recording it would mean running it against a real host. It is covered by the live
# tier (tests/test_live_cli.py) instead.
SHOTS: tuple[tuple[str, list[str]], ...] = (
    ("vm-list", ["vm", "list"]),
    ("vm-info", ["vm", "info", "zbox-35"]),
    ("vm-template-list", ["vm", "template", "list"]),
    # zbox-03 is the one fixture VM with a snapshot tree — `info` with no name lands on the
    # current one, whose parent and path exercise the fields the reads added. The clock is
    # frozen for the capture, so `age_days` records a fixed number.
    ("snapshot-list", ["vm", "snapshot", "list"]),
    ("snapshot-tree", ["vm", "snapshot", "tree", "zbox-03"]),
    ("snapshot-info", ["vm", "snapshot", "info", "zbox-03"]),
    ("host-list", ["host", "list"]),
    ("host-info", ["host", "info", "esxi11.zcli-qa.zpod.io"]),
    ("cluster-list", ["cluster", "list"]),
    ("cluster-info", ["cluster", "info", "mgmt-domain-cl01"]),
    ("vsphere-ha-info", ["cluster", "vsphere-ha", "info", "mgmt-domain-cl01"]),
    ("datastore-list", ["datastore", "list"]),
    ("datastore-info", ["datastore", "info", "NFS-01"]),
    ("datastore-cluster-list", ["datastore", "cluster", "list"]),
    ("datastore-cluster-info", ["datastore", "cluster", "info", "sddc-ds-cluster"]),
    ("datastore-files-list", ["datastore", "files", "list", "NFS-05"]),
    ("datastore-files-tree", ["datastore", "files", "list", "NFS-05", "--tree"]),
    # Inside the guest, over Tools. The fixture's guests answer the lab's own login, which
    # `payload` exports below; both are reads, and the writes (`run`, `kill`, the file
    # changes) are covered by tests/test_guest_cli.py against the same fixture.
    ("vm-guest-ps", ["vm", "guest", "ps", "zbox-35"]),
    ("vm-guest-files-list", ["vm", "guest", "files", "list", "zbox-35", "/var/log"]),
    ("network-list", ["network", "list"]),
    ("network-info", ["network", "info", "mgmt-domain-cl01-vds01-pg-vm-mgmt"]),
    ("pool-list", ["pool", "list"]),
    ("pool-info", ["pool", "info", "Resources"]),
    ("vapp-list", ["vapp", "list"]),
    ("vapp-info", ["vapp", "info", "zbox-lab"]),
    ("alarm-list", ["alarm", "list"]),
    ("find", ["find", "zbox"]),
    ("ls", ["ls", "/"]),
    ("ls-tree", ["ls", "/", "--tree"]),
    ("related", ["related", "zbox-35"]),
    # `task` is absent: the fixture has no task manager to page through — the demo's
    # running tasks are drawn from a recorded list, not from vCenter's history — so the
    # command exits 5 here rather than printing an empty payload. It is covered live.
    ("event", ["event", "esxi11.zcli-qa.zpod.io", "-n", "8"]),
)


def payload(argv: list[str]) -> object:
    """One command's `--json`, run in this process against the recorded estate."""
    from unittest import mock

    import typer
    from typer.testing import CliRunner

    from zcli_vsphere import inventory
    from zcli_vsphere.cli import Ctx, main
    from zcli_vsphere.demo import _NOW, GUEST_PASSWORD, GUEST_USER, DemoSession

    session = DemoSession()
    saved = Ctx.session
    Ctx.session = lambda self, name=None: session          # type: ignore[assignment]
    inventory.forget(session) if hasattr(inventory, "forget") else None

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        main()

    try:
        argv_saved = sys.argv
        sys.argv = ["zcli-vsphere", "--json", *argv]
        buffer = StringIO()
        # Freeze the clock to the fixture's own `_NOW` for the capture, so a relative field
        # records the same number every day rather than drifting one per night — a snapshot's
        # `age_days` is measured from now. Aware UTC, to match the createTimes it subtracts;
        # `storage._now` is the one seam that reads it.
        from datetime import UTC as _UTC
        frozen = _NOW.replace(tzinfo=_UTC)
        # The guest login the fixture answers — the lab's own — so the `vm guest` reads run
        # here the way they run against the lab rather than stopping at a prompt.
        login = {"ZCLI_VSPHERE_GUEST_USER": GUEST_USER, "ZCLI_VSPHERE_GUEST_PASSWORD": GUEST_PASSWORD}
        with mock.patch("zcli_vsphere.storage._now", lambda: frozen), \
                mock.patch.dict(os.environ, login), redirect_stdout(buffer):
            result = CliRunner().invoke(wrapper, [])
        text = buffer.getvalue() or result.stdout
    finally:
        Ctx.session = saved                                 # type: ignore[assignment]
        sys.argv = argv_saved

    if result.exit_code != 0 and not text.strip().startswith(("{", "[")):
        raise SystemExit(f"{' '.join(argv)} exited {result.exit_code}: {text[:400]}")
    return json.loads(text)


def written(name: str, data: object) -> str:
    """The file's text. Sorted and indented, because the diff is the point."""
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def record(check: bool = False) -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    stale, wrote = [], 0
    for name, argv in SHOTS:
        text = written(name, payload(argv))
        path = OUT / f"{name}.json"
        if path.exists() and path.read_text() == text:
            continue
        stale.append(name)
        if not check:
            path.write_text(text)
            wrote += 1
    current = {f"{name}.json" for name, _argv in SHOTS}
    for extra in sorted(OUT.glob("*.json")):
        if extra.name not in current:
            stale.append(f"{extra.stem} (no longer recorded)")
            if not check:
                extra.unlink()
    if check:
        print(f"{len(stale)} payload(s) stale: {', '.join(stale) or 'none'}")
    else:
        print(f"wrote {wrote} of {len(SHOTS)} payloads to {OUT.relative_to(ROOT)}")
    return len(stale)


if __name__ == "__main__":
    raise SystemExit(1 if record("--check" in sys.argv) and "--check" in sys.argv else 0)
