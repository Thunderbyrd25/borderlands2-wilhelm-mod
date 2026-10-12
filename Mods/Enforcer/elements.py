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
STATUS_LEAVES = frozenset(p.rsplit(".", 1)[-1] for p in STATUSES.values())
ICE = "GD_Ice.StatusEffect.Status_Ice"
ICE_STAND_IN = "GD_Amp.StatusEffect.Status_Amp"
HAZMAT_EVERY, HAZMAT_RANGE = 1.709, 425.0
COLD_WAR_PER_GRADE = 0.05
# Without the cryo mod Cold War slags instead of freezing (above), so its card and its second effect say slag too
# (user, 2026-10-11). TPS's InstigatedIceStatusChanceModifier becomes BL2's slag chance (only slag guns can slag, so a
# global slag chance is TPS's "with Cryo weapons"); it lives in Gaige's package, in memory whenever Wilhelm is.
SLAG_CHANCE = "D_Attributes.StatusEffectModifiers.InstigatedAmpStatusChanceModifier"
COLD_WAR_TEXT = {
    "cryo": ("When you [skill]Electrocute[-skill], [skill]Ignite[-skill], or [skill]Corrode[-skill] an enemy, there is "
             "a chance for the target to [skill]Freeze[-skill] as well. Additionally, you gain increased "
             "[skill]Freeze Chance[-skill] when using [skill]Cryo[-skill] weapons.",
             ("Freeze Chance: $NUMBER$", "Cryo Weapon Freeze Chance: $NUMBER$")),
    "slag": ("When you [skill]Electrocute[-skill], [skill]Ignite[-skill], or [skill]Corrode[-skill] an enemy, there is "
             "a chance for the target to be [skill]Slagged[-skill] as well. Additionally, you gain increased "
             "[skill]Slag Chance[-skill] when using [skill]Slag[-skill] weapons.",
             ("Slag Chance: $NUMBER$", "Slag Weapon Slag Chance: $NUMBER$")),
}
_state = {"next": 0.0, "queue": [], "logged": set(), "cold_war": None, "ice_attr": None}


def keep_cold_war() -> None:
    d = _find("SkillDefinition", COLD_WAR)
    if d is None:
        return
    mode = "cryo" if _find("StatusEffectDefinition", ICE) is not None else "slag"
    key = f"{d._path_name()}:{mode}"
    if _state["cold_war"] == key:
        return
    effects = list(d.SkillEffectDefinitions)
    pres = list(d.SkillEffectPresentations)          # [0] the proc's chance, [1] the weapon chance
    if _state["ice_attr"] is None and len(effects) > 1:     # TPS's, whatever it resolved to (a path: never hold objects)
        a = effects[1].AttributeToModify
        _state["ice_attr"] = a._path_name() if a is not None else ""
    attr = (_find("AttributeDefinition", _state["ice_attr"]) if _state["ice_attr"] else None) if mode == "cryo" \
        else _find("AttributeDefinition", SLAG_CHANCE)
    if mode == "slag" and attr is None:
        _log_once("coldwar-noattr", f"{SLAG_CHANCE} not in memory: Cold War's weapon slag chance left as it was")
    elif len(effects) > 1:
        e = effects[1]
        e.AttributeToModify = attr
        effects[1] = e
        d.SkillEffectDefinitions = effects
        if len(pres) > 1 and pres[1] is not None:
            pres[1].Attribute = attr
    text, lines = COLD_WAR_TEXT[mode]
    if str(d.SkillDescription) != text:
        d.SkillDescription = text
    for p, line in zip(pres, lines):
        if p is not None and str(p.Description) != line:
            p.Description = line
    _state["cold_war"] = key
    _log_once("coldwar-" + mode, "Cold War: " + ("freeze (cryo mod)" if mode == "cryo" else "slag (no cryo mod)"))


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
    """Every status any actor applies comes through here: his instigator and the definition's name first, a path only
    for one of his three (2026-10-11 audit: a path per call)."""
    try:
        pc = get_pc()
        if pc is None or args.InstigatedBy != pc:
            return
        d = args.StatusEffectDefinition
        if d is None or d.Name not in STATUS_LEAVES or d._path_name() not in STATUSES.values():
            return
        if not character.is_wilhelm(pc):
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
            definition = ice or _find("StatusEffectDefinition", ICE_STAND_IN)
            _apply(target, pc, definition)
            # every proc, with whether it took (slag looked absent, user 2026-10-11)
            kind_name = "STATUS_EFFECT_Ice" if ice else "STATUS_EFFECT_Amp"
            took = "?"
            try:
                kind_enum = getattr(unrealsdk.find_enum("EStatusEffectType"), kind_name, None)
                if kind_enum is not None:
                    took = bool(target.StatusEffectsComponent.IsAffectedWithStatusEffectType(kind_enum))
            except Exception:  # noqa: BLE001
                pass
            character.detail(f"elements: Cold War proc on {target.Name}: "
                             f"{definition.Name if definition else 'no status definition'} applied, affected {took}")
        now = time.monotonic()
        if now >= _state["next"]:
            _state["next"] = now + HAZMAT_EVERY
            keep_cold_war()
            _hazmat(pc)
    except Exception:  # noqa: BLE001
        _log_once("fail", "element skills failed: " + traceback.format_exc().splitlines()[-1])


def dot_self(pc, kind: str) -> str:
    """Console test (`enforcer dot fire|shock|corrode`): that element on him (Hazmat then spreads it)."""
    paths = {"fire": STATUSES["STATUS_EFFECT_Ignite"], "shock": STATUSES["STATUS_EFFECT_Shock"],
             "corrode": STATUSES["STATUS_EFFECT_Corrosive"], "corrosive": STATUSES["STATUS_EFFECT_Corrosive"]}
    path = paths.get(kind)
    if path is None or pc is None or pc.Pawn is None:
        return "usage: enforcer dot fire|shock|corrode"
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
