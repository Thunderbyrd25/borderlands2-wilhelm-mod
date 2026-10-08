"""
His action-skill meter (tools/wilhelm_hud.py: TPS's bar and Wolf's health / shield clips as one DLC bar clip, loaded by
the HUD into p1.activeAbility.placeholderTexture from his name id's GFxActionSkillStartExternalClip).

BL2's HUD leaves a DLC clip on its first frame (the Jack mod's measurement), so it is driven from here, 10 times a
second while his skill runs, as TPS's PersonalAssistActionSkill does (research 2026-10-07):
  - bar: 110 frames, 1-96 drain, seeked from the controller's ActionSkillTime (0..1 elapsed; -1 when no skill runs);
  - DroneHealth / DroneShield: frame 99 * (1 - cur / max) + 1 (1 full, 100 empty) from Wolf's health and shield;
    hidden (0) when Wolf is gone or low enough to die (health <= 2), the shield also when Wolf has none.
When the skill ends, the bar plays its end burst (frames 97-110) first: the native HUD-off notify
(WillowPawn.NotifyHUDOfEnableActionSkill(False)) is held END_SECONDS and sent from here (the Jack mod's flourish).
Every call resolves its clip again and compares _currentframe / _visible: opening a menu rebuilds activeAbility, so a
kept GFxObject goes stale (the Jack mod's lesson). Wolf comes from the action skill's own pet slot (DeathTrap), never
from a scan of every pawn.
"""
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

CLIP = "_root.p1.activeAbility.placeholderTexture"
BAR, HEALTH, SHIELD = CLIP + ".bar", CLIP + ".DroneHealth", CLIP + ".DroneShield"
DRAIN_FRAMES = 96
END_FRAME = 97
END_SECONDS = 0.7
# the burst (frames 97-110 at 24 fps, ~0.6 s) starts this long before the bar runs out, so it plays while the skill is
# still on: held off at the end, the HUD dropped the clip anyway and nothing showed (2026-10-07)
END_LEAD = 0.65
PERIOD = 0.1
_state = {"next": 0.0, "on": False, "failed": False, "logged": set(), "pending": None, "passthrough": False}


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        character.diag(f"hud: {msg}")


def _clip(movie, path):
    try:
        return movie.GetVariableObject(Path=path, Type=unrealsdk.find_class("GFxObject"))
    except Exception:  # noqa: BLE001
        return None


def _seek(movie, path, frame: int) -> bool:
    clip = _clip(movie, path)
    if clip is None:
        return False
    try:
        cur = int(clip.GetFloat(Member="_currentframe"))
    except Exception:  # noqa: BLE001
        cur = None
    if cur != frame:
        clip.GotoAndStopI(frame=frame)
    return True


def _show(movie, path, visible: bool) -> None:
    clip = _clip(movie, path)
    if clip is None:
        return
    try:
        if bool(clip.GetBool(Member="_visible")) != visible:
            clip.SetBool("_visible", visible)          # positional: its value parameter is "B"
    except Exception:  # noqa: BLE001
        clip.SetBool("_visible", visible)


def _wolf(pc):
    """The skill's pet slot (DeathtrapActionSkill.DeathTrap): Wolf while he is out."""
    try:
        skill = pc.Pawn.MyActionSkill
        return getattr(skill, "DeathTrap", None) if skill is not None else None
    except Exception:  # noqa: BLE001
        return None


def _frame_of(cur: float, top: float) -> int:
    """TPS's UpdateUI: 99 * (1 - cur / max) + 1, 0 = hidden."""
    if top <= 0:
        return 0
    return max(1, min(100, int(round(99.0 * (1.0 - cur / top) + 1.0))))


def _drone_frames(pc) -> tuple:
    w = _wolf(pc)
    try:
        if w is None or w.bDeleteMe or w.GetHealth() <= 2.0:
            return 0, 0
        return (_frame_of(w.GetHealth(), w.GetMaxHealth()),
                _frame_of(w.GetShieldStrength(), w.GetMaxShieldStrength()))
    except Exception:  # noqa: BLE001
        return 0, 0


@hook("WillowGame.WillowPawn:NotifyHUDOfEnableActionSkill", Type.PRE)
def _hud_off(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """His skill's HUD-off: the bar's end burst plays, the notify follows END_SECONDS later (_send_pending)."""
    if _state["passthrough"] or args.bEnable or not character.is_wilhelm(obj) or _state.get("burst"):
        return None                                  # (the burst already played as the bar ran out)
    try:
        from mods_base import get_pc
        pc = get_pc()
        if pc is None or pc.Pawn is None or pc.Pawn.Name != obj.Name:
            return None                              # another player's pawn: not this HUD
        movie = pc.myHUD.HUDMovie
        bar = _clip(movie, BAR) if movie is not None else None
        if bar is None:
            return None
        bar.GotoAndPlayI(frame=END_FRAME)
        for path in (HEALTH, SHIELD):
            _show(movie, path, False)
        skill = args.Skill
        _state["pending"] = (time.monotonic() + END_SECONDS, obj._path_name(),
                             (skill.Class.Name, skill._path_name()) if skill is not None else None)
        _log_once("flash", "his bar's end burst plays before the HUD turns it off")
        return Block
    except Exception:  # noqa: BLE001
        _log_once("flash-fail", "end burst failed: " + traceback.format_exc().splitlines()[-1])
        return None


def _send_pending(pc, skill_running: bool) -> None:
    pending = _state.get("pending")
    if pending is None:
        return
    at, pawn_path, skill_ref = pending
    if skill_running:
        _state["pending"] = None                     # a new cast owns the HUD now
        return
    if time.monotonic() < at:
        return
    _state["pending"] = None
    try:
        pawn = unrealsdk.find_object("WillowPlayerPawn", pawn_path)
    except ValueError:
        pawn = None
    skill = None
    if skill_ref is not None:
        try:
            skill = unrealsdk.find_object(*skill_ref)
        except ValueError:
            skill = None
    if pawn is None:
        return
    _state["passthrough"] = True
    try:
        pawn.NotifyHUDOfEnableActionSkill(Skill=skill, bEnable=False)
    except Exception:  # noqa: BLE001
        _log_once("flash-send", "the held HUD-off notify failed: " + traceback.format_exc().splitlines()[-1])
    finally:
        _state["passthrough"] = False


HOOKS = [_hud_off]


def frame(pc) -> None:
    """From body's PlayerTick, every frame: does its work 10 times a second."""
    now = time.monotonic()
    if now < _state["next"] or _state["failed"]:
        return
    _state["next"] = now + PERIOD
    try:
        if not character.is_wilhelm(pc):
            return
        t = float(pc.ActionSkillTime)
        _send_pending(pc, t >= 0)
        hud = pc.myHUD
        movie = hud.HUDMovie if hud is not None else None
        if movie is None:
            return
        if t < 0 or _state.get("pending"):
            if _state["on"]:
                _state["on"] = False
                _show(movie, HEALTH, False)
                _show(movie, SHIELD, False)
            return
        _state["on"] = True
        try:
            duration = float(pc.GetActionSkillDuration())
        except Exception:  # noqa: BLE001
            duration = 35.0
        if duration > 0 and (1.0 - min(1.0, t)) * duration <= END_LEAD:
            if not _state.get("burst"):
                clip = _clip(movie, BAR)
                if clip is not None:
                    clip.GotoAndPlayI(frame=END_FRAME)
                    _state["burst"] = True
                    _log_once("burst", "his bar's end burst plays as the skill runs out")
        else:
            _state["burst"] = False
            bar = 1 + int(round(min(1.0, t) * (DRAIN_FRAMES - 1)))
            if not _seek(movie, BAR, bar):
                _log_once("no-clip", f"{BAR} not in the HUD: his meter clip is not loaded (Gaige's or Axton's bar shows)")
                return
        _log_once("driving", "driving his meter (bar + Wolf's health / shield)")
        for path, value in zip((HEALTH, SHIELD), _drone_frames(pc)):
            if value > 0:
                _seek(movie, path, value)
                _show(movie, path, True)
            else:
                _show(movie, path, False)
    except Exception:  # noqa: BLE001
        # logged once and retried next time (a permanent stop on the first error froze the bar, 2026-10-07)
        _log_once("fail", "meter update failed: " + traceback.format_exc().splitlines()[-1])
