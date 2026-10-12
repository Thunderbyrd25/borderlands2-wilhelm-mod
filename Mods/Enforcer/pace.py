"""
The builder's pacing (2026-10-12; the first restartless launch was "super laggy"): the background build is plain
Python (the game's interpreter has no C LZO), and a Python thread that keeps running holds the GIL against the game
thread, whose every hook call (all mods' PlayerTick, PostRender, ...) then waits for a forced switch (5 ms each).

So the build thread runs only while the game thread lets it: the game thread's frame hook calls pump(budget), which
lets the worker run and waits (GIL released) until the worker parks itself at its next checkpoint() past the deadline;
between slices the worker is blocked on an Event and asks nothing of the GIL. A frame costs the slice (the budget plus
the last checkpoint's overshoot, measured in stats), nothing more. No pump (a loading screen, a stall): the build
simply waits. checkpoint() sits in the builder's inner loops (LZO, delta apply, image decode / resize, hashing);
outside a paced build (the dev tools, a build outside the game, the game thread) it is one global check.

Hang of 2026-10-12 (startup legal screen, "not responding"): the pump released the GIL inside PostRender for ~8 ms
every frame while the SDK was still importing mods on its own thread (unrealsdk.log: imports on 7268, frames on 4524).
Any other Python thread that takes the GIL in that window and then waits on an engine lock the game thread holds
deadlocks the two (the game thread cannot get the GIL back). So: setup pumps only once the main menu has started
(imports and the DLC compat pass are done by then), and the cyclic GC is off during a slice, so the worker never runs
some other code's finalizers (pyunrealsdk objects freed on a non-game thread call into the engine).
"""
import gc
import threading
import time

_on = False                    # a paced build runs
_worker = None                 # its thread ident
_deadline = 0.0
_go = threading.Event()
_parked = threading.Event()
_stop = threading.Event()
stats = {"slices": 0, "held_max": 0.0, "held_sum": 0.0, "over_max": 0.0, "timeouts": 0, "worked": 0.0, "checks": 0}
_gc = {"off": False}


def _gc_restore() -> None:
    """Game thread: the GC back on once the worker is parked (or gone)."""
    if _gc["off"]:
        _gc["off"] = False
        gc.enable()


class Stopped(Exception):
    """Raised in the worker at a checkpoint once stop() was asked: the file in hand is dropped, nothing is written."""


def checkpoint() -> None:
    if not _on or threading.get_ident() != _worker:
        return
    stats["checks"] += 1                     # a measure of work done (the progress bar's unit for the UI recipe)
    if _stop.is_set():
        raise Stopped()
    now = time.perf_counter()
    if now < _deadline:
        return
    over = now - _deadline
    if over > stats["over_max"] and stats["slices"]:
        stats["over_max"] = over
    _go.clear()
    _parked.set()
    _go.wait()
    if _stop.is_set():
        raise Stopped()


def begin() -> None:
    """In the worker, before its first piece of work: it parks at once and runs only in pumped slices."""
    global _on, _worker, _deadline
    _stop.clear()
    _worker = threading.get_ident()
    _deadline = 0.0
    stats.update(slices=0, held_max=0.0, held_sum=0.0, over_max=0.0, timeouts=0, worked=0.0, checks=0)
    _on = True
    checkpoint()


def end() -> None:
    """In the worker, when it is done (or stopped)."""
    global _on, _worker
    _on = False
    _worker = None
    _parked.set()           # the game thread's next pump turns the GC back on


def active() -> bool:
    return _on


def other_python_threads() -> list:
    """Threads other than the caller (the game thread) and the worker that are running Python right now (they have
    frames): while one does, a slice would hand it the GIL inside the game thread's frame (the startup hang)."""
    import sys
    me = threading.get_ident()
    names = {t.ident: t.name for t in threading.enumerate()}
    return [names.get(i, f"thread {i}") for i in sys._current_frames()
            if i not in (me, _worker) and not names.get(i, "").startswith("enforcer-")]


def pump(budget: float) -> float:
    """Game thread: let the worker run for about `budget` seconds; returns how long this call blocked."""
    global _deadline
    if not _on:
        _gc_restore()
        return 0.0
    t0 = time.perf_counter()
    if not _gc["off"] and gc.isenabled():
        gc.disable()
        _gc["off"] = True
    _deadline = t0 + budget
    _parked.clear()
    _go.set()
    if not _parked.wait(budget + 0.004):
        stats["timeouts"] += 1               # the worker is inside one long C call (it released the GIL): go on
    else:
        _gc_restore()                        # parked (or done): nothing of the worker runs until the next pump
    held = time.perf_counter() - t0
    stats["slices"] += 1
    stats["held_sum"] += held
    stats["worked"] += min(held, budget)
    if held > stats["held_max"]:
        stats["held_max"] = held
    return held


def stop() -> None:
    """Any thread: the worker raises Stopped at its next checkpoint (woken if parked)."""
    _stop.set()
    _go.set()


def report() -> str:
    n = stats["slices"] or 1
    return (f"{stats['slices']} slices, average {1000 * stats['held_sum'] / n:.2f} ms, longest {1000 * stats['held_max']:.2f} ms "
            f"(checkpoint overshoot up to {1000 * stats['over_max']:.2f} ms, {stats['timeouts']} waits timed out)")
