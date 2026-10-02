"""How many questions every read-only command asks, recorded against the estate.

The pictures say what a reader sees and `tests/__json__/` says what a script sees; this
records what a command *costs* — the questions it asks of the inventory layer on its way
to an answer. The counts are exact because the estate is recorded and deterministic, they
are committed, and `tools/call_drift.py` compares them with the last release on every
run: a command that quietly starts asking more is a regression a reviewer sees in a diff
rather than an operator feels on a slow vCenter.

What is counted, and what the numbers mean, is the funnel contract both session types
share — a fixture has no wire, so the wire is not what can be counted here:

* ``cached``       — a request for a whole type's rows. On a live session a miss becomes
                     one batched collector call per vim type; on the fixture it is served
                     from the recording. Either way it is one question.
* ``collect``      — an unscoped collector call: every object of a type, chosen props.
* ``collect_for``  — a batched read of named props for specific objects.
* ``prefetch``     — one object wrapped for read-once access on a page.

What this deliberately cannot see: a direct attribute read on a live managed object goes
straight through the SOAP stub, beneath every one of these funnels. That is the live
probe's job (`tools/perf_probe.py`) — the two instruments answer different halves, and
the half here is the one the suite can hold to a number on every run.

    uv run python tools/call_shots.py            # rewrite tests/__calls__/calls.json
    uv run python tools/call_shots.py --check    # say whether it is current, write nothing
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "__calls__" / "calls.json"


def counted(argv: list[str]) -> dict:
    """One command's question counts, run in this process against the recorded estate.

    The command runs *without* ``--json``: the rendered page is what an operator waits
    for, and the page is the surface that asks the extra questions a payload skips.
    """
    import typer
    from typer.testing import CliRunner

    from zcli_vsphere.cli import Ctx, main
    from zcli_vsphere.demo import DemoSession

    counts = {"cached": {}, "collect": 0, "collect_for": 0, "collect_for_objs": 0,
              "prefetch": 0}
    originals = {name: getattr(DemoSession, name)
                 for name in ("cached", "collect", "collect_for", "prefetch")}

    def counting_cached(self, tag, builder=None):
        counts["cached"][tag] = counts["cached"].get(tag, 0) + 1
        return originals["cached"](self, tag, builder)

    def counting_collect(self, vim_type, props, *args, **kwargs):
        counts["collect"] += 1
        return originals["collect"](self, vim_type, props, *args, **kwargs)

    def counting_collect_for(self, objs, props):
        objs = list(objs)
        counts["collect_for"] += 1
        counts["collect_for_objs"] += len(objs)
        return originals["collect_for"](self, objs, props)

    def counting_prefetch(self, obj, props=()):
        counts["prefetch"] += 1
        return originals["prefetch"](self, obj, props)

    session = DemoSession()
    saved = Ctx.session
    Ctx.session = lambda self, name=None: session          # type: ignore[assignment]
    DemoSession.cached = counting_cached                   # type: ignore[method-assign]
    DemoSession.collect = counting_collect                 # type: ignore[method-assign]
    DemoSession.collect_for = counting_collect_for         # type: ignore[method-assign]
    DemoSession.prefetch = counting_prefetch               # type: ignore[method-assign]

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        main()

    try:
        argv_saved = sys.argv
        sys.argv = ["zcli-vsphere", *argv]
        # The guest login the fixture answers, as `json_shots.payload` exports it: the
        # `vm guest` reads are in the budget too, and they stop at a prompt without one.
        from unittest import mock

        from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER

        login = {"ZCLI_VSPHERE_GUEST_USER": GUEST_USER, "ZCLI_VSPHERE_GUEST_PASSWORD": GUEST_PASSWORD}
        with mock.patch.dict(os.environ, login), redirect_stdout(StringIO()):
            result = CliRunner().invoke(wrapper, [])
    finally:
        Ctx.session = saved                                # type: ignore[assignment]
        for name, original in originals.items():
            setattr(DemoSession, name, original)
        sys.argv = argv_saved

    if result.exit_code != 0:
        raise SystemExit(f"{' '.join(argv)} exited {result.exit_code}")
    counts["cached"] = dict(sorted(counts["cached"].items()))
    return counts


def budgets() -> dict[str, dict]:
    """Every recorded command's counts, keyed the way the payloads are."""
    from tools.json_shots import SHOTS

    return {name: counted(list(argv)) for name, argv in SHOTS}


def written(data: dict) -> str:
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


def record(check: bool = False) -> int:
    text = written(budgets())
    current = OUT.exists() and OUT.read_text() == text
    if check:
        print("call budget is current" if current else
              f"call budget is stale — run tools/{Path(__file__).name}")
        return 0 if current else 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(record("--check" in sys.argv))
