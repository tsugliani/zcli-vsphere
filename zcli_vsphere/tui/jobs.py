"""Background transfers, owned by the app rather than by a screen.

A sync takes a minute and there is no reason to stare at it. Jobs run in app-level workers
so navigating away does not cancel them — a worker owned by a screen dies when that screen
unmounts, which mid-lease means a half-imported VM and a stranded NFC lease.

The registry is deliberately dumb: workers write state, screens read it. No callbacks into
widgets that may no longer exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SyncJob:
    """One template being pushed to one environment."""

    template: str
    env: str
    percent: float = 0.0
    sent: int = 0
    total: int = 0
    rate: float = 0.0
    item: str = ""
    method: str = ""
    state: str = "planning"  # planning · transferring · done · failed
    message: str = ""

    @property
    def running(self) -> bool:
        return self.state in ("planning", "transferring")


@dataclass
class Registry:
    """Every sync this session has started, keyed by template *and* environment.

    Both halves, because one template is pushed to several vCenters and each push is its
    own transfer. Keyed by the name alone, starting the second overwrote the first: its
    worker went on copying into a job the screen could no longer find, so its bar vanished
    from the row, `running()` stopped listing it, and the "a job just finished" reload
    fired while a gigabyte was still moving. The same key also had the Template Manager
    draw one environment's progress on another's column, and refuse a sync to a second
    vCenter with "one of those is already syncing".
    """

    jobs: dict[tuple[str, str], SyncJob] = field(default_factory=dict)

    def start(self, template: str, env: str) -> SyncJob:
        job = SyncJob(template=template, env=env)
        self.jobs[(template, env)] = job
        return job

    def get(self, template: str, env: str) -> SyncJob | None:
        return self.jobs.get((template, env))

    def running(self) -> list[SyncJob]:
        return [j for j in self.jobs.values() if j.running]

    def busy_with(self, template: str, env: str) -> bool:
        job = self.jobs.get((template, env))
        return job is not None and job.running
