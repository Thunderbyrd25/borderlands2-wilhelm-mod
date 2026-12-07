"""
Hold the action key to recall Wolf and Saint, and TPS's cooldown refund on every end (2026-10-11).

TPS (Leon's handoff: tps_re_events.md R16-R19, tps_re_skills.md section 4):
  - the key's TapActions run StartActionSkill (with the skill active: Laser Guided's paint), its HoldActions
    (WillowPlayerInput.ButtonHoldEventTime, 0.35 s in both games' DefaultInput.ini) run EndActionSkill;
  - EndActionSkill only acts after the archetype's MinimumDuration (0.5 s), and PersonalAssistActionSkill blocks the
    deactivation for the first 3 s of the skill (UpdateBlockDeactivate): a recall inside them is deferred, and the
    skill's tick completes it once the block clears;
  - every end, expiry and recall alike, goes through OnActionSkillDeactivated: ServerDestroySupportDrone (Saint's exit,
    Zero Hour where learned) and RetractDrones, a 3 s skill adding (1 - ActionSkillTime) x Cooldown_Drone (42) x 0.45
    to the cooldown's consumption rate x 0.4: 22.68 s x the unused fraction off the cooldown over 3 s; 0 at expiry.

Here (the Jack mod's recall hold, memory: recall hold + refund timing): the key is watched through
WillowUIInteraction.InputKey, the threshold read live from PlayerInput.ButtonHoldEventTime. A press while the skill
runs starts the clock; a release before the threshold is the tap (hunterkiller paints then: its press handler defers
to defer_tap while the key is down), the threshold reached is the recall. The recall ends the skill through the
engine's own expiry (its StartTime moved back past its Duration, as TPS's RetractDrones does to StartTime_Drones), so
Wolf's desummon, Saint's exit and Zero Hour run exactly as at a natural end (saint._ended -> dreadnought / hunterkiller).
The refund is paid from the tick into his cooldown pool once the cooldown runs, on TPS's clock from the end (the Jack
mod's _apply_cooldown_refund_tick: the pool's direction measured on the first slice). Local player only (co-op: later).
"""
import time
import traceback

from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

HOLD_FALLBACK = 0.35            # WillowPlayerInput.ButtonHoldEventTime when PlayerInput cannot be read
BLOCK_SECONDS = 3.0             # PersonalAssistActionSkill.UpdateBlockDeactivate
MIN_DURATION = 0.5              # ActionSkill_AirPower.MinimumDuration
COOLDOWN_DRONE = 42.0           # TPS Startup: GD_Enforcer_Skills...Cooldown_Drone BaseValue (his own cooldown, character.py)
REFUND_SHARE = 0.45             # RetractDrones' BPD: (1 - ActionSkillTime) x Cooldown_Drone x 0.45
RETRACT_RATE = 0.4              # RetractDrones E0: ActiveSkillCooldownConsumptionRate PostAdd RefundRate x 0.4
RETRACT_SECONDS = 3.0           # RetractDrones: DURATION_Timed 3.0
EXPIRY_SLACK = 0.25             # seconds left at the last sample that still count as a natural expiry (refund 0)
ACTION_SKILL_INPUT_ACTION = "ActionSkill"
IE_PRESSED, IE_RELEASED = 0, 1
_state = {"keys": None, "hold": None, "down_since": 0.0, "hold_done": False, "tap_paint": False, "cast_at": None,
          "want_end": False, "recall_t": None, "last_t": -1.0, "last_rem": None, "sample_at": 0.0,
          "recalled_at": 0.0, "refund": None, "direction": 0, "logged": set()}


def _log(msg: str) -> None:
    character.diag(f"recall: {msg}")


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        _log(msg)


def _game_now(pc) -> float:
    """The game clock (paused with the game; TPS's block and RetractDrones run on it)."""
    try:
        return float(pc.WorldInfo.TimeSeconds)
    except Exception:  # noqa: BLE001
        return time.monotonic()


def _skill_running() -> bool:
    from . import saint
    return bool(saint._state.get("skill_on"))


def _hold_seconds(pc) -> float:
    if _state["hold"] is None:
        try:
            v = float(pc.PlayerInput.ButtonHoldEventTime)
            _state["hold"] = v if 0.1 <= v <= 2.0 else HOLD_FALLBACK
        except Exception:  # noqa: BLE001
            return HOLD_FALLBACK
    return _state["hold"]


def _key_names(pc) -> set:
    """The keys bound to the action skill: WillowPlayerInput.GetKeyForAction answers for a rebound key (PlayerInput.
    Bindings is empty in this build: the Jack mod, 2026-09-22). Read again at every cast (a rebind in the options)."""
    if _state["keys"] is not None:
        return _state["keys"]
    keys = set()
    try:
        pi = pc.PlayerInput
        for only_kb in (True, False):
            try:
                n = pi.GetKeyForAction(ActionName=ACTION_SKILL_INPUT_ACTION, bOnlyKeyboardMouse=only_kb,
                                       bNoRemapping=False)
            except Exception:  # noqa: BLE001
                n = pi.GetKeyForAction(ACTION_SKILL_INPUT_ACTION, only_kb, False)
            if isinstance(n, tuple):
                n = n[0]
            if n is not None and str(n) not in ("", "None"):
                keys.add(str(n))
    except Exception:  # noqa: BLE001
        _log_once("keys-fail", "GetKeyForAction failed: " + traceback.format_exc().splitlines()[-1])
    _state["keys"] = keys or {"F", "XboxTypeS_LeftShoulder"}         # BL2's defaults when nothing can be read
    _log_once("keys:" + ",".join(sorted(_state["keys"])), f"action skill key(s): {sorted(_state['keys'])}")
    return _state["keys"]


# ---------------------------------------------------------------- the skill's start and end (saint._started / _ended)
def on_cast(pc) -> None:
    _state.update(cast_at=_game_now(pc) if pc is not None else None, want_end=False, recall_t=None, last_t=-1.0,
                  last_rem=None, keys=None, refund=None, down_since=0.0, hold_done=False, tap_paint=False)


def on_end(pc) -> None:
    """Every end: TPS's RetractDrones refund from the fraction used (the recall's own, else the last sample, which
    reads ~1 at a natural expiry: no refund)."""
    t = _state["recall_t"]
    how = "recall"
    if t is None:
        rem = _state["last_rem"]
        t = 1.0 if rem is None or rem <= EXPIRY_SLACK or _state["last_t"] < 0 else _state["last_t"]
        how = "expiry" if t >= 1.0 else "early end"
    t = max(0.0, min(1.0, t))
    _state.update(want_end=False, recall_t=None, last_rem=None, down_since=0.0, hold_done=False, tap_paint=False)
    total = (1.0 - t) * COOLDOWN_DRONE * REFUND_SHARE * RETRACT_RATE * RETRACT_SECONDS
    if total <= 0.01 or pc is None:
        _state["refund"] = None
        character.detail(f"recall: skill ended ({how}): no refund")
        return
    _state["refund"] = {"total": total, "paid": 0.0, "start": _game_now(pc), "logged": False}
    _log(f"skill ended ({how}, {t:.2f} of it used): {total:.1f} s off the cooldown over {RETRACT_SECONDS:g} s "
         f"(TPS's RetractDrones)")


# ---------------------------------------------------------------- the key
def key_held() -> bool:
    return bool(_state["down_since"]) and not _state["hold_done"]


def defer_tap(pc) -> bool:
    """hunterkiller's press handler: True when the press must not paint now (the key is still down: a tap paints on
    release, a hold recalls; or a recall has just happened)."""
    if time.monotonic() - _state["recalled_at"] < 1.0:
        return True
    if key_held():
        _state["tap_paint"] = True
        return True
    return False


@hook("WillowGame.WillowUIInteraction:InputKey", Type.PRE, hook_identifier="wilhelm_recall_key")
def _on_input_key(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        event = int(args.Event)
        if event not in (IE_PRESSED, IE_RELEASED):
            return
        if event == IE_PRESSED and not _skill_running():
            return                                          # the casting press, or no skill: nothing to time
        if event == IE_RELEASED and not _state["down_since"]:
            return
        pc = get_pc()
        if pc is None or pc.Pawn is None or str(args.Key) not in _key_names(pc):
            return
        if event == IE_RELEASED:
            done = _state["hold_done"]
            _state.update(down_since=0.0, hold_done=False, tap_paint=False)
            if not done and _skill_running() and time.monotonic() - _state["recalled_at"] >= 1.0:
                from . import hunterkiller
                hunterkiller.paint_tap(pc)                  # the tap: Laser Guided's paint
            return
        if not character.is_wilhelm(pc) or pc.Pawn.bIsInjured:
            return
        _state.update(down_since=time.monotonic(), hold_done=False, tap_paint=False)
    except Exception:  # noqa: BLE001
        _log_once("key-fail", "action key hook failed: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- the recall
def _live_skill(pc):
    from . import hunterkiller
    return hunterkiller._live_skill(pc)


def request_end(pc, why: str) -> bool:
    """The hold reached: end the skill now, or once TPS's 3 s block has passed."""
    if not _skill_running() or _state["want_end"]:
        return False
    _state["want_end"] = True
    _state["recalled_at"] = time.monotonic()
    _state["tap_paint"] = False
    since = _game_now(pc) - _state["cast_at"] if _state["cast_at"] is not None else BLOCK_SECONDS
    if since < BLOCK_SECONDS:
        character.detail(f"recall: {why} {since:.1f} s into the skill: deferred to {BLOCK_SECONDS:g} s (TPS's block)")
    return True


def _end_now(pc) -> None:
    _state["want_end"] = False
    s = _live_skill(pc)
    if s is None:
        return
    try:
        t = float(pc.ActionSkillTime)
    except Exception:  # noqa: BLE001
        t = _state["last_t"]
    _state["recall_t"] = max(0.0, min(1.0, t)) if t >= 0 else None
    # the engine's own expiry ends it next tick: elapsed > Duration whatever clock StartTime counts in
    s.StartTime = s.StartTime - (float(s.Duration) + 1.0)
    _log(f"recalled ({t:.2f} of the skill used): Wolf and Saint retire as at its end")


def frame(pc) -> None:
    """From body's PlayerTick (the local Wilhelm): the hold's clock, a deferred recall, the fraction used, the refund."""
    try:
        now = time.monotonic()
        if _skill_running():
            if _state["down_since"] and not _state["hold_done"] and now - _state["down_since"] >= _hold_seconds(pc):
                _state["hold_done"] = True
                request_end(pc, "action key held")
            if now >= _state["sample_at"]:
                _state["sample_at"] = now + 0.1
                t = float(pc.ActionSkillTime)
                if t >= 0:
                    _state["last_t"] = t
                    try:
                        _state["last_rem"] = (1.0 - t) * float(pc.GetActionSkillDuration())
                    except Exception:  # noqa: BLE001
                        _state["last_rem"] = None
            if _state["want_end"]:
                cast = _state["cast_at"]
                elapsed = _game_now(pc) - cast if cast is not None else BLOCK_SECONDS
                if elapsed >= max(BLOCK_SECONDS, MIN_DURATION):
                    _end_now(pc)
        elif _state["refund"] is not None:
            _refund_tick(pc)
    except Exception:  # noqa: BLE001
        _state["want_end"] = False
        _log_once("frame-fail", "recall tick failed: " + traceback.format_exc().splitlines()[-1])


def _refund_tick(pc) -> None:
    """The refund off his cooldown pool, paid on TPS's clock: what is owed by now (the share of the 3 s since the end)
    less what is paid. BL2 starts the cooldown a moment after the end: the first cooldown frame pays what is owed."""
    r = _state["refund"]
    now = _game_now(pc)
    try:
        if not pc.IsActionSkillOnCooldown():
            if now - r["start"] > RETRACT_SECONDS + 5.0:
                _state["refund"] = None                  # the cooldown never ran (a map change): nothing to pay
            return
        pool = pc.SkillCooldownPool.Data
        if pool is None:
            return
        owed = r["total"] * min(1.0, max(0.0, now - r["start"]) / RETRACT_SECONDS) - r["paid"]
        if owed <= 0.0:
            return
        if not r["logged"]:
            r["logged"] = True
            character.detail(f"recall: refund starts {now - r['start']:.2f} s after the end (cooldown "
                             f"{float(pc.GetSkillCooldownTimeRemaining()):.1f} s left)")
        current = float(pool.GetCurrentValue())
        if _state["direction"] == 0:
            before = float(pc.GetSkillCooldownTimeRemaining())
            pool.SetCurrentValue(Value=max(0.0, current - owed))
            if float(pc.GetSkillCooldownTimeRemaining()) > before + 0.01:       # the pool counts up: refund by adding
                _state["direction"] = -1
                pool.SetCurrentValue(Value=min(float(pool.GetMaxValue()), current + owed))
            else:
                _state["direction"] = 1
            _log(f"cooldown pool counts {'down' if _state['direction'] > 0 else 'up'}")
        elif _state["direction"] > 0:
            pool.SetCurrentValue(Value=max(0.0, current - owed))
        else:
            pool.SetCurrentValue(Value=min(float(pool.GetMaxValue()), current + owed))
        r["paid"] += owed
        if r["paid"] >= r["total"] - 0.001:
            _state["refund"] = None
            character.detail(f"recall: refund of {r['total']:.1f} s paid; cooldown "
                             f"{float(pc.GetSkillCooldownTimeRemaining()):.1f} s left")
    except Exception:  # noqa: BLE001
        _state["refund"] = None
        _log_once("refund-fail", "cooldown refund failed: " + traceback.format_exc().splitlines()[-1])


def reset() -> None:
    """Map change / mod off: nothing pending."""
    _state.update(want_end=False, recall_t=None, refund=None, down_since=0.0, hold_done=False, tap_paint=False,
                  cast_at=None)


def status() -> str:
    r = _state["refund"]
    return (f"hold {_state['hold'] or HOLD_FALLBACK:g} s on {sorted(_state['keys']) if _state['keys'] else '?'}; "
            f"recall pending {_state['want_end']}; refund "
            + (f"{r['paid']:.1f} of {r['total']:.1f} s paid" if r else "none"))


HOOKS = [_on_input_key]
