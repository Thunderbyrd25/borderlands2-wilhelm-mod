"""
Divert Power refills his shield through ShieldPassiveRegenerationRate (TPS's DivertPower_Active, native in his package),
and in BL2 a shield filled that way never counts as recharged: a nova shield and Emergency Response (both armed again by
a full recharge) stayed spent (the user, 2026-10-09). SetShieldStrength is the path that fires the shield's own events
(the Jack mod's finding), so a shield that broke and was then filled while Divert Power ran is set again through it,
one point short and then full, from the tick (never inside a damage hook: those events can re-enter TakeDamage).
"""
import time
import traceback

import unrealsdk

from . import character

DIVERT_ACTIVE = "GD_Enforcer_Skills.CyberCommando.DivertPower_Active"
PERIOD = 0.1
_state = {"next": 0.0, "broken": False, "diverted": False, "logged": set()}


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        character.diag("shields: " + msg)


def _divert_running(pc) -> bool:
    try:
        d = unrealsdk.find_object("SkillDefinition", DIVERT_ACTIVE)
    except ValueError:
        return False
    return pc.GetSkillManager().GetActiveSkillForInstigatorByDefinition(pc, d) is not None


def frame(pc) -> None:
    now = time.monotonic()
    if now < _state["next"]:
        return
    _state["next"] = now + PERIOD
    try:
        if not character.is_wilhelm(pc) or pc.Pawn is None:
            return
        pawn = pc.Pawn
        mx, cur = float(pawn.GetMaxShieldStrength()), float(pawn.GetShieldStrength())
        if mx <= 0:
            return
        if cur <= 0:
            _state["broken"], _state["diverted"] = True, False
            return
        if _state["broken"] and _divert_running(pc):
            _state["diverted"] = True
        if cur >= mx:
            if _state["broken"] and _state["diverted"]:
                pawn.SetShieldStrength(ShieldValue=max(0.0, mx - 1.0))
                pawn.SetShieldStrength(ShieldValue=mx)
                _log_once("rearm", f"Divert Power filled the shield ({mx:.0f}): set full again so it counts as recharged")
            _state["broken"] = _state["diverted"] = False
    except Exception:  # noqa: BLE001
        _log_once("fail", "tick failed: " + traceback.format_exc().splitlines()[-1])
