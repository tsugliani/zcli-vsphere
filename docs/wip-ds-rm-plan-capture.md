# The `ds-rm-plan` capture is pinned to a previous take — waiting on the lab

A session note under the `wip-*` convention: hand-written, nothing reads it, deleted when
the work lands.

**What is pinned.** Every CLI capture was retaken against `zcli-qa` at 0.3.10 except
`ds-rm-plan`, which shows what `datastore rm` would do. The guard that makes that command
safe refuses a datastore with anything registered on it — and every NFS share in the lab
now holds something, NFS-04 included, since that is where `zbox-13.6` was restored to.
The previous capture is kept in its place: it is still a true plan for the command; it is
the estate that no longer offers a subject.

**What unblocks it.** The lab's owner moving `zbox-13.6` (or whatever now sits on the
emptiest NFS share) off one datastore, so an empty one exists to plan a removal against.
Then:

    uv run python tools/cli_shots.py zcli-qa     # retakes ds-rm-plan with the rest
    uv run python tools/readme_shots.py          # if any README copy reads it

**Why this file exists.** The debt was recorded only in commit `87694e4f`'s message,
which scrolls away; this is the durable note, per AGENTS.md §1's one hand-written
exception.
