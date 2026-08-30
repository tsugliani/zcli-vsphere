#!/usr/bin/env python
"""Where the wire time goes, measured against a real vCenter — the live half of the
performance instruments.

`tools/call_shots.py` counts the questions a command asks of the inventory layer, exactly
and hermetically, on every run. What it cannot see is the wire: the container-view round
trips under a `collect`, a direct attribute read slipping through the stub, the
milliseconds. This is the instrument for that half: a scripted pass over the expensive
commands, one process per command the way an operator pays for it, spans recorded by
`telemetry.instrument_stub` on the live SOAP stub.

    uv run python tools/perf_probe.py zcli-qa                 # run, print, write JSON
    uv run python tools/perf_probe.py zcli-qa -o before.json  # name the file
    uv run python tools/perf_probe.py --diff before.json after.json

The output file is not committed: it measures one lab on one afternoon. What is committed
is the changelog sentence the diff justifies — the proof protocol in AGENTS.md §4 rule 5
wants the payloads unchanged (`json_shots`), the pixels unchanged (the snapshot suite),
the budget down (`call_shots`), and this diff for the milliseconds.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The pass: listings, the heavy pages, and the two whole-inventory walks. Read-only,
# every one. Object names are the QA lab's — the same estate the captures come from.
PASS: tuple[list[str], ...] = (
    ["vm", "list"],
    ["host", "list"],
    ["datastore", "list"],
    ["network", "list"],
    ["cluster", "list"],
    ["vm", "info", "cloudproxy"],
    ["host", "info", "esxi11.zcli-qa.zpod.io"],
    ["datastore", "info", "NFS-01"],
    ["datastore", "info", "mgmt-domain-cl01-ds-vsan01"],
    ["find", "cloud"],
    ["related", "cloudproxy"],
    ["ls", "/"],
)


def probe_one(env: str, argv: list[str]) -> dict:
    """One command, one process, spans read back as JSON.

    A child process per command on purpose: a shared process would share the session, and
    the second command would measure a warm cache the operator's shell never has.
    """
    child = (
        "import io, json, sys, contextlib\n"
        f"sys.argv = ['zcli-vsphere', '-e', {env!r}, *{argv!r}]\n"
        "from zcli_vsphere import telemetry\n"
        "from zcli_vsphere.cli import main\n"
        "code = 0\n"
        "try:\n"
        "    with contextlib.redirect_stdout(io.StringIO()):\n"
        "        main()\n"
        "except SystemExit as e:\n"
        "    code = e.code if isinstance(e.code, int) else 0\n"
        "spans = [dict(name=s.name, calls=s.calls, total=round(s.total, 4),\n"
        "              worst=round(s.worst, 4)) for s in telemetry.snapshot()]\n"
        "print(json.dumps(dict(exit=code, elapsed=round(telemetry.run_elapsed() or 0, 3),\n"
        "                      spans=spans)))\n"
    )
    run = subprocess.run((sys.executable, "-c", child), cwd=ROOT,
                         capture_output=True, text=True, check=False)
    if run.returncode != 0 or not run.stdout.strip():
        return {"argv": argv, "error": (run.stderr or "no output").strip()[-400:]}
    record = json.loads(run.stdout.strip().splitlines()[-1])
    wire = [s for s in record["spans"] if s["name"].startswith("soap.")]
    record.update(
        argv=argv,
        round_trips=sum(s["calls"] for s in wire),
        wire_ms=round(sum(s["total"] for s in wire) * 1000),
    )
    return record


def _refuse_any_mutation() -> None:
    """A probe measures reads, one process per command against the live lab — so a mutating
    command in the pass would *run* against it. Gated the same way the capture tool gates its
    shots: an allow-list judgement (`cli_shots.is_read_only`), not a promise the list above
    stays read-only. A command added tomorrow that changes something stops the pass here."""
    sys.path.insert(0, str(ROOT / "tools"))
    from cli_shots import is_read_only

    for argv in PASS:
        read_only, offending = is_read_only(argv)
        if not read_only:
            raise SystemExit(f"perf_probe refuses to run a command that is not read-only: "
                             f"{' '.join(argv)} (offending word: {offending!r})")


def run_pass(env: str) -> dict:
    from zcli_vsphere import __version__

    _refuse_any_mutation()
    results = [probe_one(env, argv) for argv in PASS]
    for record in results:
        line = " ".join(record["argv"])
        if "error" in record:
            print(f"{line:<45} FAILED  {record['error'][:60]}")
            continue
        print(f"{line:<45} {record['elapsed']:>6.2f}s  {record['round_trips']:>4} rt  "
              f"{record['wire_ms']:>6} ms wire")
    return {"env": env, "version": __version__, "results": results}


def diff(before_path: str, after_path: str) -> None:
    before = {tuple(r["argv"]): r for r in json.loads(Path(before_path).read_text())["results"]}
    after = {tuple(r["argv"]): r for r in json.loads(Path(after_path).read_text())["results"]}
    print(f"{'command':<45} {'round trips':>18} {'wire':>16}")
    for argv in before:
        b, a = before[argv], after.get(argv)
        if a is None or "error" in b or "error" in a:
            continue
        print(f"{' '.join(argv):<45} "
              f"{b['round_trips']:>7} → {a['round_trips']:<8} "
              f"{b['wire_ms']:>6} → {a['wire_ms']:<6} ms")


def main() -> int:
    args = sys.argv[1:]
    if args[:1] == ["--diff"]:
        diff(args[1], args[2])
        return 0
    env = args[0]
    out = Path(args[args.index("-o") + 1]) if "-o" in args else \
        Path(f"perf-probe-{env}.json")
    record = run_pass(env)
    out.write_text(json.dumps(record, indent=1) + "\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
