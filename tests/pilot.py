"""Driving the TUI from a test, once, instead of 174 times.

`test_tui_contract.py` builds an app, runs it, waits, and reads a widget in 113 places.
The waiting is the part that had drifted: `for _ in range(N): await pilot.pause()` appears
174 times with **fourteen different values of N** — 3, 4, 5, 6, 8, 10, 12, 14, 16, 20, 24,
30, 40 and 200. Fourteen separately-tuned flakiness budgets, each set by whoever wrote the
test and none of them measured. A number that is too small is a test that fails on a slow
machine; too large is a suite that takes longer than it needs to, everywhere, forever.

:func:`settle` replaces all of them with one rule: pump the event loop until nothing is
scheduled and no worker is running, up to a ceiling. That is the condition every one of
those loops was approximating, and it is both faster in the common case — most screens
settle in two or three pauses — and safer in the slow one, because it waits for the actual
signal rather than for a guess about how many frames it takes.

:func:`page_text` is the other repeated shape: open an object's detail page and read what
it drew. Tests asserting on drawn text used to reach for `inspect.getsource` instead, which
passes when the string is present and the section never renders.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

# Enough pauses for a screen that is genuinely working — a detail page building on a
# thread, a wizard fetching a descriptor. Reached only when something never settles, in
# which case the assertion that follows is a better error message than a timeout here.
CEILING = 200


async def settle(pilot, *, ceiling: int = CEILING) -> None:
    """Pump the event loop until the app has nothing left to do.

    "Nothing left" is: no active workers, and a pause that produced no further work. The
    second half matters because a worker's callback schedules the repaint that the test is
    about to assert on, so stopping at "no workers" reads a screen one frame early.
    """
    for _ in range(ceiling):
        workers = getattr(pilot.app, "workers", None)
        if workers is not None and len(workers._workers):
            # Something is on a thread. `pause()` with no delay is the wait that answers
            # "is this process still working", which is exactly the question here.
            await pilot.pause()
            continue
        # Nothing is running, so there is nothing to wait *for* — only messages to flush.
        # That wait is not free: Textual detects idleness by sampling wall clock against
        # process time, so a bare `pause()` sleeps 20 ms however quiet the app is, and
        # this is called several times over in a hundred and twenty tests. `pause(0)`
        # drains the screen's queue and yields the loop, which is the half that mattered.
        # Measured over the three TUI files: 3041 idle pauses costing 107 s became 1568
        # costing 56 s, and every one of the 481 tests still passes.
        await pilot.pause(0)
        if workers is not None and len(workers._workers):
            continue  # the flush started something
        # One more, to let whatever the last worker posted actually draw.
        await pilot.pause(0)
        return
    await pilot.pause()


@asynccontextmanager
async def running(session=None, *, size: tuple[int, int] = (110, 34)):
    """An app on a demo vCenter, settled and ready to be asserted on.

    The three lines every one of these tests opens with — build the session, build the
    app, run it — with the pauses handled.
    """
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    app = ZcliApp(session or DemoSession())
    async with app.run_test(size=size) as pilot:
        await settle(pilot)
        yield app, pilot


async def open_screen(app, pilot, screen):
    """Push a screen and wait for it to have drawn itself."""
    app.push_screen(screen)
    await settle(pilot)
    return screen


def page_text(tag: str, name: str | None = None, *, size: tuple[int, int] = (110, 40),
              session=None) -> str:
    """Everything an object's detail page drew, as plain text.

    For assertions about what a page *says*. The alternative — and what a dozen tests did —
    is to assert the string appears in the method's source, which passes just as happily
    when the section it belongs to never renders at all.
    """
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.detail import DetailScreen

    live = session or DemoSession()

    async def run() -> str:
        async with running(live, size=size) as (app, pilot):
            # The app's own cache, not a fresh read: `rows_for` hands back a copy, and a
            # page built from a row the app has never seen is a page whose relations —
            # the hosts under a cluster, the VMs on a datastore — resolve against nothing.
            rows = app.session.cached(tag)
            row = next(r for r in rows if name is None or r.get("name") == name)
            screen = await open_screen(app, pilot, DetailScreen(row))
            return screen._sections().plain

    return asyncio.run(run())
