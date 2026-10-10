"""
His two element skills whose TPS halves BL2 cannot run (the skills audit, 2026-10-10).

  Hazmat Containment Systems (Dreadnought): the resistances are TPS's own data and work; the spread was TPS-only
    nodes (OzBehavior_GetRandomEnemyInRange / OzBehavior_ForceSpreadStatusEffect: stubs in BL2). Here: while he
    burns, is shocked or corroded, every 1.709 s that element is applied to a random enemy within 425 u, his.
  Cold War (Hunter-Killer): when he Ignites, Electrocutes or Corrodes an enemy, a 5 % x grade chance to Freeze it.
    TPS's freeze is GD_Ice.StatusEffect.Status_Ice: the cryo mod's when it is loaded (its own hook then freezes the
    pawn); without it, BL2's slag (Status_Amp) stands in (soft compat, the user's rule for TPS elements).

Statuses are applied from the next tick, never inside the hook that saw them (StatusEffectsComponent.
ApplyStatusEffect, his instigator).
"""
import random
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

HAZMAT = "GD_Enforcer_Skills.Dreadnought.HazmatContainmentSystems"
COLD_WAR = "GD_Enforcer_Skills.HunterKiller.ColdWar"
STATUSES = {"STATUS_EFFECT_Ignite": "GD_Incendiary.StatusEffect.Status_Incendiary",
            "STATUS_EFFECT_Shock": "GD_Shock.StatusEffect.Status_Shock",
            "STATUS_EFFECT_Corrosive": "GD_Corrosive.StatusEffect.Status_Corrosive"}
ICE = "GD_Ice.StatusEffect.Status_Ice"
ICE_STAND_IN = "GD_Amp.StatusEffect.Status_Amp"
HAZMAT_EVERY, HAZMAT_RANGE = 1.709, 425.0
COLD_WAR_PER_GRADE = 0.05
_state = {"next": 0.0, "queue": [], "logged": set()}


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        character.diag("elements: " + msg)


def _find(cls, path):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _grade(pc, path) -> int:
    d = _find("SkillDefinition", path)
    return int(pc.GetSkillGradeByDef(d)) if d is not None else 0


def _causer(controller):
    """The damage causer a damage-over-time status needs: ApplyStatusEffect reads its DPS from
    DamageCauser.GetStatusEffectBaseDamage (none: the call stopped there and no DoT landed, 2026-10-10). The
    instigator's held weapon, as a gun's own status hit passes."""
    try:
        return controller.Pawn.Weapon if controller is not None and controller.Pawn is not None else None
    except Exception:  # noqa: BLE001
        return None


def _apply(target, pc, definition) -> None:
    comp = getattr(target, "StatusEffectsComponent", None)
    if comp is None or definition is None:
        return
    causer = _causer(pc)
    if causer is None and definition.bDoesDamageOverTime:
        _log_once("nocauser", f"no weapon to cause {definition.Name}: not applied")
        return
    try:
        comp.ApplyStatusEffect(InstigatedBy=pc, DamageType=None, StatusEffectDefinition=definition,
                               DamageCauser=causer, HitRegion=None)
    except TypeError:
        _log_once("apply-sig", "ApplyStatusEffect wants more arguments: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- Cold War
@hook("WillowGame.StatusEffectsComponent:ApplyStatusEffect", Type.POST, hook_identifier="wilhelm_coldwar")
def _status_applied(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        d = args.StatusEffectDefinition
        if d is None or d._path_name() not in STATUSES.values():
            return
        pc = get_pc()
        if pc is None or args.InstigatedBy != pc or not character.is_wilhelm(pc):
            return
        target = obj.Owner
        if target is None or target == pc.Pawn:
            return
        g = _grade(pc, COLD_WAR)
        if g <= 0 or random.random() >= COLD_WAR_PER_GRADE * g:
            return
        _state["queue"].append(("cold", target._path_name()))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- Hazmat
def _enemies_near(pc, at, limit):
    me = pc.Pawn
    out = []
    p = pc.WorldInfo.PawnList
    while p is not None:
        try:
            if p.Class.Name == "WillowAIPawn" and p.GetHealth() > 0 and me.IsEnemy(p):
                L = p.Location
                if (L.X - at.X) ** 2 + (L.Y - at.Y) ** 2 + (L.Z - at.Z) ** 2 <= limit * limit:
                    out.append(p)
        except Exception:  # noqa: BLE001
            pass
        p = p.NextPawn
    return out


def _hazmat(pc) -> None:
    if _grade(pc, HAZMAT) <= 0:
        return
    comp = getattr(pc.Pawn, "StatusEffectsComponent", None)
    if comp is None:
        return
    enum = unrealsdk.find_enum("EStatusEffectType")
    for name, path in STATUSES.items():
        if not comp.IsAffectedWithStatusEffectType(getattr(enum, name)):
            continue
        near = _enemies_near(pc, pc.Pawn.Location, HAZMAT_RANGE)
        if near:
            target = random.choice(near)
            _apply(target, pc, _find("StatusEffectDefinition", path))
            _log_once("hazmat:" + name, f"Hazmat: spread {name.rsplit('_', 1)[-1]} to {target.Name}")


def frame(pc) -> None:
    """From body's PlayerTick (Wilhelm only)."""
    try:
        queue, _state["queue"] = _state["queue"], []
        for kind, path in queue:
            target = _find("WillowAIPawn", path)
            if target is None or target.GetHealth() <= 0:
                continue
            ice = _find("StatusEffectDefinition", ICE)
            _apply(target, pc, ice or _find("StatusEffectDefinition", ICE_STAND_IN))
            _log_once("cold:" + ("ice" if ice else "amp"), "Cold War: " + (
                "froze an enemy (the cryo mod's Status_Ice)" if ice else "no cryo mod: slag instead of freeze"))
        now = time.monotonic()
        if now >= _state["next"]:
            _state["next"] = now + HAZMAT_EVERY
            _hazmat(pc)
    except Exception:  # noqa: BLE001
        _log_once("fail", "element skills failed: " + traceback.format_exc().splitlines()[-1])


def dot_self(pc, kind: str) -> str:
    """Console test (`wilhelm dot fire|shock|corrode`): that element on him (Hazmat then spreads it)."""
    paths = {"fire": STATUSES["STATUS_EFFECT_Ignite"], "shock": STATUSES["STATUS_EFFECT_Shock"],
             "corrode": STATUSES["STATUS_EFFECT_Corrosive"], "corrosive": STATUSES["STATUS_EFFECT_Corrosive"]}
    path = paths.get(kind)
    if path is None or pc is None or pc.Pawn is None:
        return "usage: wilhelm dot fire|shock|corrode"
    # his own controller as the source is friendly fire: nothing landed (2026-10-10). A nearby enemy's, else none
    near = _enemies_near(pc, pc.Pawn.Location, 5000.0)
    armed = [p for p in near if p.Controller is not None and getattr(p, "Weapon", None) is not None]
    source = armed[0].Controller if armed else None     # its gun causes the DoT (_causer)
    if source is None:
        return "no armed enemy within 5000 u to burn you (a DoT needs an attacker's gun)"
    _apply(pc.Pawn, source, _find("StatusEffectDefinition", path))
    affected = False
    try:
        enum = unrealsdk.find_enum("EStatusEffectType")
        name = {"fire": "STATUS_EFFECT_Ignite", "shock": "STATUS_EFFECT_Shock"}.get(kind, "STATUS_EFFECT_Corrosive")
        affected = bool(pc.Pawn.StatusEffectsComponent.IsAffectedWithStatusEffectType(getattr(enum, name)))
    except Exception:  # noqa: BLE001
        pass
    return f"{kind} applied to Wilhelm (source {source.Name if source else 'none'}): affected {affected}"


HOOKS = [_status_applied]
