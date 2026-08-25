#!/usr/bin/env python
"""Capture the CLI's own output as SVG, so the website can show both surfaces.

The TUI's pictures come out of the snapshot suite, which means a screen cannot appear on
the website unless a test renders it. The CLI had no equivalent: its examples were typed
by hand into the page, and one of them named a field that did not exist.

So these are captured the same way an operator would — by running the command with
`--svg`, against a real vCenter — and committed beside the TUI shots. A live environment
is needed to refresh them, like `tools/capture.py`; the site builds from what is committed.

    uv run python tools/cli_shots.py cloud
    uv run python tools/cli_shots.py cloud --only host-info

The pairing with a TUI shot is in `tools/site_data.py`: a use case names one of each, and
the website offers them as two tabs over the same question.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "website" / "assets" / "cli"

# Only these estates may appear in a picture. They are nested, temporary labs built to
# validate this tool; anything else is somebody's actual infrastructure.
LAB_DOMAINS = (".zpod.io", ".zpod.lab", ".cloud.lab")

# The configuration these run against — deliberately not the operator's own. `env list`,
# `doctor` and `--all-envs find` print whatever is registered, so capturing against a
# personal config publishes every vCenter in it: two of them ended up in 42 files, the
# website, the build book and the search index, and stayed there for eight releases. A
# capture-only config cannot leak an estate it does not contain.
#
# `refuse_foreign_environments` is the half that does not depend on remembering this: it
# reads whichever config is actually in use and stops before the first shot if anything in
# it sits outside `LAB_DOMAINS`.
CAPTURE_CONFIG = Path(
    os.environ.get("ZCLI_VSPHERE_CAPTURE_CONFIG")
    or Path.home() / ".config" / "zcli-vsphere-captures"
)

# How many captures run at once. Six because that is where the wall time stops falling on
# the machine this is refreshed from — past it the vCenter is not the limit and neither is
# the network, the box simply runs out of cores to start interpreters on. `--jobs` lowers
# it for an estate that would rather not answer six at a time.
JOBS = 6

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_size import CLI_WIDTH  # noqa: E402

sys.path.insert(0, str(ROOT))
from zcli_vsphere import config  # noqa: E402

# ── the one capture that changes an estate ───────────────────────────────────────────
#
# `vm hw upgrade` works once per machine. After it the VM is at the newest version and the
# same command answers "Virtual machine compatibility is already up-to-date" and exits 5 —
# so a capture pointed at a VM that stays produces a real picture once and a refusal at
# every refresh after. That is not hypothetical: this shot was pointed at `zbox-03`, went
# stale the moment `zbox-03` had been upgraded, and the website carried a hardware-upgrade
# picture from a previous generation until somebody noticed.
#
# So the machine is made for the picture. `zbox-13.6` deploys at vmx-14 and lands powered
# off, which is exactly the state the shot needs; the upgrade in the picture is a real one;
# and the VM is destroyed before the run ends. Nothing in the lab is left changed, and the
# next refresh takes the same picture rather than a photograph of a refusal.
#
# Deployed first and destroyed last, outside the pool: a `vm rm` racing the capture that
# needs the machine is the one ordering this must not get wrong.
STAGED_VM = "zbox-hwshot"

# The other way a capture may name a mutating verb: because the picture *is* the tool
# refusing it. `vm-hw-refused` upgrades a running VM, which vSphere will not do, and the
# refusal is the whole content of the shot. Nothing changes, which is why it is safe — and
# what makes that checkable is the exit code, so a shot listed here must expect a non-zero
# one. A refusal capture that expects success is a capture that succeeded in changing
# something.
REFUSALS = frozenset({"vm-hw-refused"})

STAGED: dict[str, dict[str, list[list[str]]]] = {
    "vm-hw-upgrade": {
        # `rm` first, so a run that died before its teardown does not leave a machine that
        # is already upgraded — which would make this shot fail exactly the way it fails
        # when it is pointed at a VM that stays.
        "make": [["vm", "rm", STAGED_VM, "-y"], ["vm", "deploy", "--template", "zbox-13.6",
                                                 "--name", STAGED_VM]],
        "drop": [["vm", "rm", STAGED_VM, "-y"]],
    },
}



# (name, [command], expected exit, environment). The terminal width is not part of a shot:
# it comes from `tools/capture_size.py`, which the TUI snapshots read too, because the two
# surfaces sit side by side on every page of the website and two widths there is the
# comparison arguing with itself. It was seven widths — 100, 104, 110, 118, 120, 124, 130 —
# each chosen by whoever hit a truncation that day, and the website scales a capture to its
# column, so they rendered at seven different zoom levels beside each other.
#
# The exit code is part of the shot. A `--section ?` listing and a refused value both exit
# 2 *by design*, and they are two of the outputs most worth showing: what this tool does
# when you ask it something it cannot answer is a feature, not a failure to screenshot.
SHOTS: list[tuple] = [
    ("vm-list", ["vm", "list", "--limit", "8"]),
    ("vm-info", ["vm", "info", "zbox-35", "-s", "identity, utilisation, vmware-tools"]),
    ("host-info", ["host", "info", "esxi11.zcli-qa.zpod.io",
                   "-s", "state, hardware, load"]),
    ("host-storage", ["host", "info", "esxi11.zcli-qa.zpod.io", "-s", "storage-devices"]),
    ("host-network", ["host", "info", "esxi11.zcli-qa.zpod.io",
                      "-s", "network-topology, vmkernel-ports"]),
    ("ds-info", ["datastore", "info", "NFS-01"]),
    ("find", ["find", "zbox"]),
    ("updates", ["env", "version"]),
    ("events", ["event", "esxi11.zcli-qa.zpod.io", "-n", "8"]),
    # The top-level twin of `events`, which is where this question now lives.
    ("tasks", ["task", "-n", "8"]),
    # The filters, which are what turn a wall of history into an answer.
    ("tasks-filtered", ["task", "-n", "60", "--name", "nas", "--since", "7d"]),
    ("nic-targets", ["vm", "net", "targets", "zbox-35"]),
    ("inspect", ["inspect", "esxi11.zcli-qa.zpod.io"]),
    # One per page that had no picture. Read-only every one of them: a screenshot is not
    # worth changing an estate for, and a console URL is never captured at all because it
    # carries a one-shot ticket.
    ("find-all-envs", ["--all-envs", "find", "zbox"]),
    # Two named environments, which is the other half of the same idea and the one the
    # "two vCenters, one question" page is about.
    ("updates-two", ["-e", "zcli-qa, cloud", "env", "version"]),
    ("find-fields", ["find", "esxi", "--type", "h",
                     "--fields", "name,ver,cpu,mem", "--sort", "-cpu"]),
    ("find-sections", ["host", "info", "esxi11.zcli-qa.zpod.io", "--section", "?"], 2),
    ("vm-utilisation", ["vm", "info", "zbox-35", "-s", "utilisation, resources"]),
    ("vm-storage", ["vm", "info", "zbox-35", "-s", "storage, guest-filesystems"]),
    ("vm-network", ["vm", "info", "zbox-35", "-s", "network"]),
    ("cluster-info", ["cluster", "info", "mgmt-domain-cl01", "-s", "capacity, utilisation, per-host"]),
    ("cluster-drs", ["cluster", "info", "mgmt-domain-cl01", "-s", "drs, high-availability"]),
    # The only lab with vSAN, so this one names its own environment.
    ("ds-vsan", ["datastore", "info", "mgmt-domain-cl01-ds-vsan01", "-s", "vsan"]),
    ("ds-list", ["datastore", "list"]),
    ("net-list", ["network", "list"]),
    ("host-list", ["host", "list"]),
    ("host-evacuation", ["host", "info", "esxi11.zcli-qa.zpod.io", "-s", "evacuation"]),
    ("template-list", ["template", "list"]),
    ("env-list", ["env", "list"]),
    # No `--json` shot: the tool refuses `--svg` alongside it, because machine output goes
    # straight to stdout and never reaches the recorder — the picture would be blank. The
    # website shows that payload as text, which is what it is.
    ("refused", ["vm", "info", "zbox-35", "--section", "nope"], 2),
    ("related", ["related", "zbox-35"]),
    ("ls", ["ls", "/"]),
    ("index", ["index", "list"]),
    ("alarms", ["alarm", "list"]),
    ("vapp-list", ["vapp", "list"]),
    # `zbox-lab` holds the two DHCP boxes. A vApp had to exist for this to be a picture of
    # anything: no lab had one, and the capture that stood here for releases was named
    # `vapp-info` and contained `vapp list` — a listing under a name the website used on a
    # page about reading *one*.
    ("vapp-info", ["vapp", "info", "zbox-lab"]),
    ("net-info", ["network", "info", "mgmt-domain-cl01-vds01-pg-vm-mgmt"]),
    ("pool-list", ["pool", "list"]),
    ("pool-info", ["pool", "info", "Resources"]),
    # No `--help` shot: Click prints it straight to stdout without going through the
    # console this records, so the picture would be blank. The keymap page shows the TUI's
    # help overlay instead, which is the same question answered by the other surface.
    ("doctor", ["doctor"]),
    # `vm snapshot` reads and only reads — see the note on `REFUSED_VERBS`. The tree is
    # the one worth a picture: the shape is the information.
    ("snapshot-list", ["-e", "zcli-qa, cloud", "vm", "snapshot", "list"]),
    ("snapshot-tree", ["-e", "vcf910400", "vm", "snapshot", "tree"]),
    ("snapshot-info", ["-e", "vcf910400", "vm", "snapshot", "info", "vcflicense"]),
    # The type markers, and the same listing without them.
    ("no-icons", ["--no-icons", "ls", "/"]),
    # Mounting is additive and this one is the read that precedes it; the mount itself is
    # a state change and is never captured — see `REFUSED_VERBS`.
    ("vmknics", ["host", "vmknics"]),
    # `--dry-run` is the only form of a mount a screenshot may be taken of: the verb
    # itself is refused below, and "this one would fail anyway" is exactly the reasoning
    # that shut a vCenter down once already.
    # Short enough that the echoed command fits one line at the capture width: it wrapped,
    # and the guard that the text half and the picture half of a capture agree reads the
    # first line of each.
    ("ds-mount-plan", ["--dry-run", "datastore", "add", "NFS-06",
                       "--server", "nfs.zcli-qa.zpod.io", "--folder", "/NFS-06"]),
    # The hardware upgrade, which is a *change* and is captured deliberately — on a machine
    # made for the picture and destroyed after it. See `STAGED` below for why it cannot be
    # pointed at a VM that stays.
    ("vm-hw-upgrade", ["vm", "hw", "upgrade", STAGED_VM, "-y"]),
    ("vm-hw-refused", ["vm", "hw", "upgrade", "zbox-35", "-y"], 2),
    # Data sets, read rather than written. The access columns are the point of the picture:
    # `GUEST` is what decides whether the feature does anything at all, and the one set to
    # NONE is there so the warning is in the shot rather than described beside it.
    ("guest-datasets", ["vm", "guest", "list", "zbox-35"]),
    # The other half of the bulk write: one `vm guest set-all` put this whole firewall
    # configuration on the VM, and this is it read back — including the nft rule, which is
    # the multi-line value most likely to have arrived as one line, and which happens to be
    # the rule that opens management ssh on a box you cannot yet reach.
    ("guest-bundle", ["vm", "guest", "get-all", "zbox-36", "-d", "com.zpod.fw"]),
    # The other direction. Both keys here were written *by the guest* with
    # `vmtoolsd --cmd datasets-set-entry`, over no network, and read back from vCenter.
    ("guest-beacon", ["vm", "guest", "get-all", "zbox-35", "-d", "com.zpod.beacon"]),
    # Every environment's index, in inventory order, with what the index is for above it.
    ("index-refresh", ["index", "refresh", "--all-envs"]),
    # There was a `vm shutdown vcsa -y` here, captured for the power section on the
    # grounds that it refuses. It does not: `vcsa` is the appliance the environment is
    # served by, Tools was running, and the exit 5 in its expectation was the session
    # dying mid-call. It shut down a vCenter for three days and the picture of it was
    # published as a feature. The guard in `ops` stops the command; this list stops the
    # idea — see `REFUSED_VERBS` below.
    # No `config path` shot: it prints the operator's home directory, and a published
    # screenshot is not the place for one. `doctor` is the same information redacted.
]


# Nothing here may change an estate. A screenshot is not worth a power operation, and the
# judgement "this one refuses anyway" is exactly the judgement that was wrong: it read the
# expected exit code as proof of a refusal when it was proof of a disconnect. So the rule
# is on the verb, checked before anything runs, rather than on a reading of what the verb
# will do this time.
REFUSED_VERBS = frozenset({
    # `mount` and `add` put a datastore on a host. Additive, reversible only from the
    # client, and still an estate change — so they are refused here like every other one,
    # and the website shows `--dry-run` instead.
    "mount", "shutdown", "off", "on", "reset", "restart", "suspend", "resume", "rm",
    "destroy", "delete", "create", "deploy", "clone", "move", "migrate", "sync",
    "maintenance", "evacuate", "revert", "add", "edit", "set", "connect", "disconnect",
    "keys", "acknowledge", "ack", "enter", "exit",
    # `upgrade` was missing, and the one capture that changes an estate travelled through
    # this list unnoticed because of it — documented in a comment as an exception while
    # the guard believed it was an ordinary read. It is refused now, and the exception is
    # declared in `STAGED` below where a reader will find it.
    "upgrade",
})

# Group names, not actions. `net list` and `vm net targets` read; `net` is refused only
# where a mutating leaf follows it, which the words above already catch.
# `snapshot` is here rather than above because every leaf under it reads: `list`, `tree`
# and `info`, and there is deliberately no fourth. Were one ever added it would be called
# `create`, `revert` or `rm`, and all three are refused by name above.
GROUPS = frozenset({"vm", "host", "cluster", "datastore", "network", "ds", "net",
                    "pool", "vapp", "template",
                    "env", "alarm", "config", "index", "snapshot"})


# The verbs whose `--dry-run` is a print and a return, checked by reading the command
# rather than assumed: `ds mount` and `ds add` resolve the hosts, print the plan and stop
# before a single `CreateNasDatastore` is dispatched. Both conditions have to hold — the
# flag *and* membership here — because "it would not have changed anything" on its own is
# the reasoning that shut a vCenter down, and it was wrong for the same reason it looks
# right: it was a judgement about what the command would do rather than a fact about what
# it can do.
DRY_RUN_SAFE = frozenset({"mount", "add"})


def is_read_only(argv: list[str]) -> tuple[bool, str]:
    """Whether a shot only reads. Returns the offending word when it does not.

    A hyphenated verb is judged on its **first** word, because that is where the action is:
    `set-all` writes exactly as `set` does, and matching the whole token let it through
    this list the day it was added. `get-all` is unaffected — `get` is not a refused verb,
    and it is not refused for being hyphenated but for what it does.
    """
    dry = "--dry-run" in argv
    for word in argv:
        if word.startswith("-"):
            continue
        if word.lower() in GROUPS:
            continue
        action = word.lower().split("-", 1)[0]
        if action in REFUSED_VERBS:
            if dry and action in DRY_RUN_SAFE:
                continue
            return False, word
    return True, ""


def foreign_identities(environments) -> list[str]:
    """The identities in these environments that name something outside the lab domains.

    Both halves of an environment, not just the host. The account is written
    `administrator@<domain>` and `env list` prints it beside the host, so an estate can be
    named by the login even where every host is a lab — which is the field the reported
    leak actually travelled in. A bare local account with no `@` names no domain and is
    judged by its host alone.

    Pure, and separate from the refusal below, so a test can hand it rows and watch it
    answer rather than grep this file for the call.
    """
    out: set[str] = set()
    for env in environments:
        host = str(getattr(env, "host", "") or "")
        user = str(getattr(env, "user", "") or "")
        candidates = [host]
        if "@" in user:
            candidates.append(user.rsplit("@", 1)[-1])
        for candidate in candidates:
            named = candidate.strip().lower()
            if named and not named.endswith(LAB_DOMAINS):
                out.add(host if candidate is host else user)
    return sorted(out)


def refuse_foreign_environments(config_dir: Path) -> list[str]:
    """Every environment the captures can see, or an exit naming the ones they must not.

    Fail closed, and before the first shot rather than after the fifty-second: a picture
    of somebody's production vCenter is not something you can take back once it is in a
    commit, a website and a search index. Reads whichever configuration is actually in
    use, so pointing this at the wrong directory is caught rather than trusted.
    """
    os.environ["ZCLI_VSPHERE_CONFIG_DIR"] = str(config_dir)
    try:
        environments = list(config.load().environments.values())
    except Exception as exc:  # noqa: BLE001 - a config that cannot be read is a refusal
        raise SystemExit(
            f"cannot read the capture configuration at {config_dir}\n"
            f"  {exc}\n"
            "  Create it with the lab environments only — copying your own config and "
            "removing everything else is enough:\n"
            f"    cp -a ~/.config/zcli-vsphere/. {config_dir}/\n"
            f"    ZCLI_VSPHERE_CONFIG_DIR={config_dir} zcli-vsphere env rm <the others>"
        ) from exc

    foreign = foreign_identities(environments)
    if foreign:
        raise SystemExit(
            "refusing to capture: the configuration these shots would run against holds "
            "an estate outside the lab domains\n"
            + "".join(f"    {named}\n" for named in foreign)
            + f"  Allowed: {', '.join('*' + d for d in LAB_DOMAINS)}\n"
            f"  Remove them from {config_dir} — `env list` and `doctor` print every "
            "registered environment, so a picture would carry them into the website, the "
            "build book and the search index."
        )
    return sorted(env.name for env in environments)


def capture(env: str, name: str, argv: list[str], width: int,
            expect: int = 0) -> tuple[bool, str]:
    """Take one shot, as a picture and as text. A run that does not end as expected
    leaves both old shots in place.

    Returns whether it worked and the line to print for it, rather than printing: several
    of these run at once, and a caller that owns the printing can keep the report in the
    order the shots are declared instead of the order they happen to finish.

    `--svg` writes on every exit path — deliberately, because the reason to want a picture
    of a terminal is usually that something went wrong in it. That makes it exactly the
    wrong thing to point straight at a committed screenshot: a lab that went unreachable
    mid-refresh replaced a good capture with a picture of a connection error, and the
    website showed it. The shot is written beside the target and moved over it only when
    the run ended the way the shot says it should.
    """
    import shutil
    import tempfile

    ok, verb = is_read_only(argv)
    # The exemption is by shot name, never by verb: the refused list stays complete, and a
    # capture is let through only when `STAGED` says this tool built the machine it changes
    # and will destroy it in the same run. A new mutating shot is refused until somebody
    # writes down how it stages itself, which is the question that matters.
    if not ok and name not in STAGED and name not in REFUSALS:
        return False, (f"  ! {name}: refused — `{verb}` can change an estate, and a "
                       "screenshot is not a reason to")

    OUT.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="zcli-shot-"))
    # Two files, one run: the picture and the same output as text. They have to come from
    # the same invocation or the website ends up showing a command's output beside the
    # output of running it again a minute later, which is where "the numbers disagree"
    # bug reports come from.
    finals = {suffix: OUT / f"{name}.{suffix}" for suffix in ("svg", "html")}
    targets = {suffix: staging / f"{name}.{suffix}" for suffix in ("svg", "html")}
    # `-e cloud --all-envs find vcsa` is a contradiction on the face of it: it names one
    # environment and then asks for all of them. The picture carries the command now, so
    # a shot that says which environments it wants does not get the default prefixed to
    # it — what is in the image has to be a line somebody would actually type.
    names_its_own = "--all-envs" in argv or "-e" in argv or "--env" in argv
    prefix = [] if names_its_own else ["-e", env]
    result = subprocess.run(
        ["uv", "run", "zcli-vsphere", *prefix, *argv,
         "--svg", str(targets["svg"]), "--html", str(targets["html"])],
        cwd=ROOT, capture_output=True, text=True,
        # The CLI draws to the terminal width it is told about; a capture has no terminal.
        env={**os.environ, "ZCLI_VSPHERE_CONFIG_DIR": str(CAPTURE_CONFIG),
             "COLUMNS": str(width)},
    )
    if result.returncode != expect or not all(path.exists() for path in targets.values()):
        shutil.rmtree(staging, ignore_errors=True)
        kept = " (kept the previous one)" if finals["svg"].exists() else ""
        return False, (f"  ! {name}: exit {result.returncode}{kept} "
                       f"{result.stderr.strip()[:110]}")
    for suffix, path in targets.items():
        shutil.move(str(path), finals[suffix])
    shutil.rmtree(staging, ignore_errors=True)
    sizes = " + ".join(f"{finals[s].stat().st_size // 1024} KB" for s in ("svg", "html"))
    return True, f"  ✓ {name}  ({sizes})"


def stage(env: str, argv: list[str]) -> tuple[bool, str]:
    """Run one staging command against the lab.

    Deliberately not `capture`: these are the commands `is_read_only` exists to refuse, and
    they are allowed here because they are not pictures — they build the machine a picture
    needs and then remove it. Nothing they do is written to `docs/`.
    """
    result = subprocess.run(
        ["uv", "run", "zcli-vsphere", "-e", env, *argv],
        cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, "ZCLI_VSPHERE_CONFIG_DIR": str(CAPTURE_CONFIG),
             "COLUMNS": str(CLI_WIDTH)},
    )
    return result.returncode == 0, (result.stderr or result.stdout).strip()[:110]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env", help="which registered environment to capture against")
    parser.add_argument("--only", help="one shot by name")
    parser.add_argument("--jobs", type=int, default=JOBS, metavar="N",
                        help=f"how many captures to run at once (default {JOBS})")
    args = parser.parse_args()

    wanted = [shot for shot in SHOTS if not args.only or shot[0] == args.only]
    if not wanted:
        sys.exit(f"no shot named {args.only!r} — have: "
                 + ", ".join(shot[0] for shot in SHOTS))

    known = refuse_foreign_environments(CAPTURE_CONFIG)
    print(f"capturing {len(wanted)} CLI shots against {args.env}, {args.jobs} at a time")
    print(f"  config {CAPTURE_CONFIG} · environments: {', '.join(known)}")
    # Each shot is its own `uv run zcli-vsphere`, and most of what that costs is starting
    # Python: measured against zcli-qa, one invocation takes 1.0 s of which 0.8 s is uv,
    # the interpreter and the imports. Fifty-three of them in a row spent 43 of their 69
    # seconds doing nothing else. They are all reads — `is_read_only` above refuses
    # anything that is not, and a test holds it to that — and none of them touches another
    # one's files, so there is no reason to make them wait for each other. Six at a time
    # takes the same run to 18 s.
    failed = []
    # Staging runs before the pool and teardown after it, both outside the concurrency:
    # a `vm rm` racing the capture that needs the machine is the one ordering here that
    # must not go wrong. `make` for a shot that is not being taken is work nobody asked
    # for, so only the wanted shots are staged.
    staging = {name: STAGED[name] for name, *_ in wanted if name in STAGED}
    for name, plan in staging.items():
        for argv in plan["make"]:
            ok, said = stage(args.env, argv)
            # `make` starts by removing a machine that is usually not there, and a removal
            # that finds nothing is the ordinary case rather than a failure.
            if not ok and argv[:2] != ["vm", "rm"]:
                print(f"  ! {name}: could not be staged — {' '.join(argv)}: {said}")
                failed.append(name)
        if name not in failed:
            print(f"  · staged {name} on {STAGED_VM}")
    try:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            started = []
            for shot in wanted:
                name, argv = shot[0], shot[1]
                if name in failed:
                    continue
                expect = shot[2] if len(shot) > 2 else 0
                env = shot[3] if len(shot) > 3 else args.env
                started.append(
                    (name, pool.submit(capture, env, name, argv, CLI_WIDTH, expect)))
            # Reported in the order the shots are declared, not the order they finish: this
            # list is read against `SHOTS` when a picture looks wrong, and a jumbled one is
            # the same list with the useful part taken out.
            for name, future in started:
                ok, line = future.result()
                print(line)
                if not ok:
                    failed.append(name)
    finally:
        # However the run ended, including a keyboard interrupt: a machine left behind is
        # both litter in somebody's lab and the thing that makes the next run fail, since
        # a leftover is already upgraded.
        for plan in staging.values():
            for argv in plan["drop"]:
                ok, said = stage(args.env, argv)
                print(f"  · removed {STAGED_VM}" if ok
                      else f"  ! {STAGED_VM} could not be removed: {said}")
    if failed:
        sys.exit(f"{len(failed)} failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
