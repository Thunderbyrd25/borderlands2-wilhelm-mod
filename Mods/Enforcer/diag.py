"""
The mod's diagnostic logging and its stopwatch (the Jack mod's diag.py, ported 2026-10-11).

Logging: character.diag() used to append every line to its log (sdk_mods/enforcer_diag.log; wilhelm_diag.log before
0.9.0) forever (2 MB by 2026-10-11: every cast, spawn, heal-beam edge and Cold War proc). Now a line is written when
the MODS menu setting "Diagnostic logging" is on, or when it is one of the always-kept kinds below (setup summaries, registrations, anything that failed or is
missing). detail() is diagnostic-logging only, whatever the text says. The file is trimmed to its last KEEP_LINES lines
at every launch and again whenever a session has written another TRIM_EVERY lines.

The stopwatch behind `enforcer perf <secs>`: body's PlayerTick books every part of its frame work and its 1 s tick
through section(), and every hook of the mod is wrapped at import (instrument) so its calls are counted too; with the
window closed a booking is one branch. When the window ends the table goes to the SDK log (and the diag file): calls/s,
ms/s, mean and worst call per part, sorted by ms/s.
"""
import os
import time

import unrealsdk

TAG = "[Enforcer]"
GAME_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIAG_FILE = os.path.join(GAME_ROOT, "sdk_mods", "enforcer_diag.log")
KEEP_LINES = 2000
TRIM_EVERY = 5000
enabled = False
_option = None
_written = [0]

# written whatever the setting (substrings of the message): one line per setup step and anything that went wrong
KEEP = (
    "failed", "FAILED", "missing", "not resident", "not found", "not loaded", "unreadable", "not in it", "error",
    "Error", "Traceback", "registered", "registration", "unregistered", "blocked", "boost:", "roster art", "HUD bar",
    "HUD action-skill art", "cooldown pool", "PawnArchetypePath", "SkillTreePath", "loaded in", "objects rooted",
    "on-demand package names", "banks bound", "InstallNamedDLC", "compat pass", "class mods:", "skill caps",
    "unlocks:", "libraries:", "slot machines", "defaults unlocked", "Hard to Kill", "first launch", "mod enabled",
    "mod disabled", "roster", "diagnostic logging", "perf:",
)


def _trim(keep: int = KEEP_LINES) -> None:
    try:
        if not os.path.isfile(DIAG_FILE):
            return
        with open(DIAG_FILE, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        if len(lines) <= keep:
            return
        with open(DIAG_FILE, "w", encoding="utf-8") as fh:
            fh.writelines(lines[-keep:])
    except OSError:
        pass


_trim()         # at session start: the file never grows past one session plus the last KEEP_LINES lines


def _write(msg: str) -> None:
    """SDK log and the diag file (appended and flushed at once: unrealsdk.log is rewritten at every launch and keeps
    nothing of a test run once the game is started again, 2026-10-04)."""
    unrealsdk.logging.info(f"{TAG} {msg}")
    try:
        with open(DIAG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            if msg.startswith(("setup:", "build:")) or "save" in msg:
                fh.flush()
                os.fsync(fh.fileno())        # setup / save-load lines reach the disk even if the game then hangs
    except OSError:
        return
    _written[0] += 1
    if _written[0] % TRIM_EVERY == 0:
        _trim()


def info(msg: str) -> None:
    if enabled or any(k in msg for k in KEEP):
        _write(msg)


def always(msg: str) -> None:
    _write(msg)


def flushed(msg: str) -> None:
    """The diag file whatever the setting, flushed to disk at once: the line before a call that may end the game."""
    try:
        with open(DIAG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
            fh.flush()
            os.fsync(fh.fileno())
    except OSError:
        return
    _written[0] += 1


def detail(msg: str) -> None:
    """Diagnostic logging only, whatever the message says."""
    if enabled:
        _write(msg)


def set_enabled(on: bool) -> None:
    global enabled
    on = bool(on)
    if on == enabled:
        return
    enabled = on
    _write(f"diagnostic logging {'on' if on else 'off'}")


def _on_change(callback) -> dict:
    """mods_base renamed on_change to on_change_anytime; players run both (the Jack mod's diag.on_change)."""
    try:
        import inspect
        from mods_base import BoolOption
        name = "on_change_anytime" if "on_change_anytime" in inspect.signature(BoolOption).parameters else "on_change"
    except Exception:  # noqa: BLE001
        name = "on_change_anytime"
    return {name: callback}


def make_option():
    """The BoolOption for build_mod(options=...); its saved value applies as the settings load."""
    global _option
    from mods_base import BoolOption
    _option = BoolOption("Diagnostic logging", False, "On", "Off",
                         description="Detailed log for bug reports, in sdk_mods\\enforcer_diag.log.",
                         **_on_change(lambda _opt, value: set_enabled(value)))
    return _option


def set_from_console(on: bool) -> None:
    """`enforcer diag on|off`: through the option, so the setting is saved with the mod's."""
    if _option is not None:
        _option.value = on
    set_enabled(on)


# ---------------------------------------------------------------- the stopwatch (enforcer perf <secs>)
timing = False
_stats: dict = {}                 # name -> [calls, total seconds, worst seconds]
_window = {"start": 0.0, "until": 0.0, "frames": 0}


def _book(name: str, dt: float) -> None:
    s = _stats.get(name)
    if s is None:
        _stats[name] = [1, dt, dt]
    else:
        s[0] += 1
        s[1] += dt
        if dt > s[2]:
            s[2] = dt


def section(name: str, t0: float) -> float:
    """Book the time since t0 under `name`; returns now, so sections chain: t = diag.section("x", t)."""
    now = time.perf_counter()
    if timing:
        _book(name, now - t0)
    return now


def run(name: str, fn, *args):
    """fn(*args), booked under `name` while the window is open."""
    if not timing:
        return fn(*args)
    t0 = time.perf_counter()
    try:
        return fn(*args)
    finally:
        _book(name, time.perf_counter() - t0)


def frame() -> None:
    """Once per PlayerTick of the local player: closes the window when it is over."""
    if not timing:
        return
    _window["frames"] += 1
    if time.monotonic() >= _window["until"]:
        stop()


def start(seconds: float) -> str:
    global timing
    _stats.clear()
    _window.update(start=time.perf_counter(), until=time.monotonic() + max(1.0, seconds), frames=0)
    timing = True
    return f"perf: timing for {max(1.0, seconds):.0f} s (the table follows in the log)"


def stop() -> None:
    global timing
    timing = False
    for line in report().splitlines():
        always("perf: " + line)


def report(top: int = 40) -> str:
    span = max(1e-6, time.perf_counter() - _window["start"])
    frames = _window["frames"]
    rows = sorted(_stats.items(), key=lambda kv: kv[1][1], reverse=True)
    # every line of the mod's Python runs inside one of its hooks (the PlayerTick hook holds the frame and 1 s parts,
    # which are listed for the breakdown): the total is the hooks' sum
    total = sum(s[1] for name, s in rows if name.startswith("hook "))
    lines = [f"{span:.1f} s window, {frames} frames ({frames / span:.0f} fps); mod Python {total / span * 1000:.2f} ms "
             f"per second ({total / max(1, frames) * 1000:.3f} ms per frame); top {min(top, len(rows))} of {len(rows)}:",
             f"{'ms/s':>7} {'calls/s':>8} {'mean us':>8} {'worst ms':>9}  part"]
    for name, (calls, tot, worst) in rows[:top]:
        lines.append(f"{tot / span * 1000:7.3f} {calls / span:8.1f} {tot / calls * 1e6:8.1f} {worst * 1000:9.2f}  {name}")
    return "\n".join(lines)


def instrument(hooks) -> None:
    """Wrap each mods_base HookType's callback with a timer (before the mod enables them: HookType.enable registers
    __wrapped__ as it is then)."""
    for h in hooks:
        try:
            inner = h.__wrapped__
            name = getattr(inner, "__module__", "?").split(".")[-1] + "." + getattr(inner, "__name__", "?")
            targets = ",".join(fn.split(":")[-1] for fn, _ in h.hook_funcs) or "?"
            label = f"hook {name} <- {targets}"
        except Exception:  # noqa: BLE001
            continue

        def wrapper(obj, args, ret, func, _inner=inner, _label=label):
            if not timing:
                return _inner(obj, args, ret, func)
            t0 = time.perf_counter()
            try:
                return _inner(obj, args, ret, func)
            finally:
                _book(_label, time.perf_counter() - t0)

        wrapper.__name__ = getattr(inner, "__name__", "wrapper")
        wrapper.__qualname__ = getattr(inner, "__qualname__", "wrapper")
        wrapper.__module__ = getattr(inner, "__module__", __name__)
        h.__wrapped__ = wrapper
