"""
Wolf and Saint react to the player, as TPS's PersonalAssistActionSkill does (research 2026-10-07: its natives fire
OnPlayerKillPawn / OnPlayerCriticalHitPawn / OnPlayerLowHealth / OnPlayerInjuredByCriticalHit into the action skill's
graph, which picks Wolf or Saint 50/50 and has that drone speak). Our action skill is Gaige's graph, so the events come
from here and the drone's dialog event is fired on it directly; the PersonalAssistant dialog group's own chance nodes
keep TPS's frequency.
  - kill: an enemy dies with this player as the killer (WillowAIPawn.Died);
  - crit: the HUD's critical-hit text for this player (WillowHUDGFxMovie.AddCriticalText);
  - injured: health falls under 30 % (TPS's LowHealthPercent edge), checked 4 times a second.
Not here: OnPlayerInjuredByCriticalHit (BL2 has no clean hook for a crit taken; his own pain-crit line plays natively).
"""
import random
import time
import traceback

from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

TAGS = {"kill": "VOBD_PersonalAssistant_React_PL_Kill",
        "crit": "VOBD_PersonalAssistant_React_PL_Score_Critical_Hit",
        "injured": "VOBD_PersonalAssistant_React_PL_Injured"}
LOW_HEALTH = 0.3
PERIOD = 0.25
_state = {"next": 0.0, "low": False, "logged": set()}


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        character.diag(f"reactions: {msg}")


def _drones(pc) -> list:
    """Wolf (the action skill's pet slot) and Saint, those that are out."""
    out = []
    try:
        w = pc.Pawn.MyActionSkill.DeathTrap
        if w is not None and not w.bDeleteMe:
            out.append(w)
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import saint
        s = saint._current()
        if s is not None:
            out.append(s)
    except Exception:  # noqa: BLE001
        pass
    return out


def react(pc, kind: str) -> None:
    if pc is None or not character.is_wilhelm(pc):
        return
    drones = _drones(pc)
    _log_once("seen:" + kind, f"player's {kind} seen; {len(drones)} drone(s) out")
    if not drones:
        return
    who = random.choice(drones)
    try:
        from . import voice
        if voice.trigger(who, TAGS[kind]):
            _log_once("react:" + kind, f"{who.Name} reacts to the player's {kind}")
    except Exception:  # noqa: BLE001
        _log_once("fail:" + kind, f"{kind} reaction failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowAIPawn:Died", Type.PRE, hook_identifier="wilhelm_react_kill")
def _died(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    pc = get_pc()
    killer = args.Killer
    if pc is not None and killer is not None and killer.Name == pc.Name:
        react(pc, "kill")


@hook("WillowGame.WillowHUDGFxMovie:AddCriticalText", Type.PRE, hook_identifier="wilhelm_react_crit")
def _crit(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _log_once("crit-text", f"critical text seen: {args.MessageString!r}")
    react(get_pc(), "crit")


def frame(pc) -> None:
    """From body's PlayerTick: the low-health edge."""
    now = time.monotonic()
    if now < _state["next"]:
        return
    _state["next"] = now + PERIOD
    try:
        pawn = pc.Pawn
        if pawn is None or not character.is_wilhelm(pc):
            return
        top = float(pawn.GetMaxHealth())
        low = top > 0 and float(pawn.GetHealth()) < LOW_HEALTH * top and not pawn.IsInjured()
        if low and not _state["low"]:
            react(pc, "injured")
        _state["low"] = low
    except Exception:  # noqa: BLE001
        pass


HOOKS = [_died, _crit]
