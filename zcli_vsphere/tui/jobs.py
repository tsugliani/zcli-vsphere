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
    """Every sync this session has started, keyed by template name."""

    jobs: dict[str, SyncJob] = field(default_factory=dict)

    def start(self, template: str, env: str) -> SyncJob:
        job = SyncJob(template=template, env=env)
        self.jobs[template] = job
        return job

    def get(self, template: str) -> SyncJob | None:
        return self.jobs.get(template)

    def running(self) -> list[SyncJob]:
        return [j for j in self.jobs.values() if j.running]

    def busy_with(self, template: str) -> bool:
        job = self.jobs.get(template)
        return job is not None and job.running

    def forget(self, template: str) -> None:
        self.jobs.pop(template, None)
