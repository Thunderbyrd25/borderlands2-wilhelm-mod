"""
His two element skills whose TPS halves BL2 cannot run (the skills audit, 2026-10-10).

  Hazmat Containment Systems (Dreadnought): the resistances are TPS's own data and work; the spread was TPS-only
    nodes (OzBehavior_GetRandomEnemyInRange / OzBehavior_ForceSpreadStatusEffect: stubs in BL2). Here: while he
    burns, is shocked or corroded, every 1.709 s that element is applied to a random enemy within 425 u, his.
  Cold War (Hunter-Killer): when he Ignites, Electrocutes or Corrodes an enemy, a 5 % x grade chance to Freeze it.
    TPS's freeze is GD_Ice.StatusEffect.Status_Ice: the cryo mod's while that mod is enabled (its own hook then
    freezes the pawn); without it, BL2's slag (Status_Amp) stands in (soft compat, the user's rule for TPS elements).

Statuses are applied from the next tick, never inside the hook that saw them (StatusEffectsComponent.
ApplyStatusEffect, his instigator), and a 4 Hz scan of enemies' active statuses catches any the hook did not see.
Console: `enforcer coldwar [n]` logs the next n status applications he causes and the rolls; `enforcer coldwar
force` makes the next one proc.
"""
import json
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
CRYO_MOD_NAME = "Cryo"                  # the cryo mod's build_mod(name=...)
LEAF_TYPES = {p.rsplit(".", 1)[-1]: k for k, p in STATUSES.items()}
COLD_WAR_SCAN_EVERY = 0.25              # the active-status scan (see _scan)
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
_state = {"next": 0.0, "queue": [], "logged": set(), "cold_war": None, "ice_attr": None,
          "scan_next": 0.0, "rolled": {}, "watch": 0, "watched": set(), "force": False}


def keep_cold_war() -> None:
    d = _find("SkillDefinition", COLD_WAR)
    if d is None:
        return
    mode = cold_war_mode()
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


def _cryo_enabled() -> bool:
    """The cryo mod is installed AND turned on: mods_base's registry, else its settings file. Its objects alone say
    nothing: they stay loaded after it is turned off, and the Claptastic Voyage mod's base package has its own
    GD_Ice.StatusEffect.Status_Ice at the same path (2026-10-13)."""
    try:
        from mods_base import get_ordered_mod_list
        for m in get_ordered_mod_list():
            if m.name == CRYO_MOD_NAME:
                return bool(m.is_enabled)
    except Exception:  # noqa: BLE001
        pass
    try:
        from mods_base import SETTINGS_DIR
        with open(SETTINGS_DIR / f"{CRYO_MOD_NAME}.json", encoding="utf-8") as fh:
            return bool(json.load(fh).get("enabled", False))
    except Exception:  # noqa: BLE001
        return False


def cold_war_mode() -> str:
    """'cryo' (freeze: the cryo mod's Status_Ice, its own hook freezes the pawn) only while the cryo mod is on and
    Status_Ice is in memory; 'slag' otherwise."""
    return "cryo" if _cryo_enabled() and _find("StatusEffectDefinition", ICE) is not None else "slag"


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
    comp = getattr(target, "StatusEffectComp", None)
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
# Why it never procced (2026-10-13): every freeze/slag went through _apply, which read the pawn's
# "StatusEffectsComponent"; BL2's WillowPawn property is StatusEffectComp (WillowGame.upk), so getattr gave None and
# nothing was ever applied (Hazmat's spread the same). The 10-10 "froze an enemy" line was logged whether or not the
# freeze landed. Detection now has two routes into one roll per affliction (BL2's own rule: ApplyStatusEffect sends
# its "status applied" skill event only when the target was not already affected): this hook (queues, never rolls or
# applies here) and a 4 Hz scan of enemies' ActiveStatusEffects for one of his three with him as EventInstigator,
# which does not depend on how the status was applied.
def _mine(pc, instigator) -> bool:
    if instigator is None or pc is None:
        return False
    if instigator == pc:
        return True
    try:
        return pc.Pawn is not None and instigator.Pawn == pc.Pawn
    except Exception:  # noqa: BLE001
        return False


@hook("WillowGame.StatusEffectsComponent:ApplyStatusEffect", Type.POST, hook_identifier="wilhelm_coldwar")
def _status_applied(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Every status any actor applies comes through here: the definition's name first (a str compare), then his
    instigator; a path only for one of his three. Queued for the next tick (never applied in here)."""
    try:
        d = args.StatusEffectDefinition
        if d is None:
            return
        watch = _state["watch"] > 0
        kind = LEAF_TYPES.get(d.Name)
        if kind is None and not watch:
            return
        pc = get_pc()
        inst = args.InstigatedBy
        mine = _mine(pc, inst)
        target = obj.Owner
        if watch and target is not None and (pc is None or target != pc.Pawn):
            causer = args.DamageCauser
            if mine or inst is None or (causer is not None and getattr(causer, "Instigator", None) == pc.Pawn):
                _state["watch"] -= 1
                if kind is not None:
                    _state["watched"].add((target._path_name(), kind))
                _watch_log(f"status {d._path_name()} on {target.Name} [{target.Class.Name}]: instigator "
                           f"{inst.Class.Name + ' ' + inst.Name if inst is not None else 'None'} (his {mine}), causer "
                           f"{causer.Name if causer is not None else 'None'}"
                           + ("" if kind is not None else ": not Ignite/Shock/Corrode"))
        if kind is None or not mine or d._path_name() != STATUSES[kind]:
            return
        if target is None or target == pc.Pawn or not character.is_wilhelm(pc) or len(_state["queue"]) > 64:
            return
        _state["queue"].append(("hook", target._path_name(), kind))
    except Exception:  # noqa: BLE001
        _log_once("hook-fail", "Cold War hook failed: " + traceback.format_exc().splitlines()[-1])


def _watch_log(msg: str) -> None:
    from . import diag
    diag.always("elements: coldwar watch: " + msg)


def _scan(pc) -> None:
    """Enemies with one of his three statuses on them now (his controller as the status's EventInstigator): a new
    (pawn, element) pair is rolled once; a pair is forgotten when that status is gone, so the next Ignite rolls
    again."""
    me = pc.Pawn
    if me is None:
        return
    now = time.monotonic()
    current = set()
    p = pc.WorldInfo.PawnList
    while p is not None:
        try:
            if p != me:
                comp = getattr(p, "StatusEffectComp", None)
                active = comp.ActiveStatusEffects if comp is not None else None
                if active is not None and len(active) and p.GetHealth() > 0:
                    for ase in active:
                        d = ase.StatusEffectDefinition
                        kind = LEAF_TYPES.get(d.Name) if d is not None else None
                        if kind is not None and _mine(pc, ase.EventInstigator) and me.IsEnemy(p):
                            path = p._path_name()
                            current.add((path, kind))
                            _roll(pc, p, path, kind, "scan")
        except Exception:  # noqa: BLE001
            pass
        p = p.NextPawn
    rolled = _state["rolled"]
    for key in [k for k, t in rolled.items() if k not in current and now - t > 1.0]:
        del rolled[key]


def _roll(pc, target, path: str, kind: str, source: str) -> None:
    """One roll per affliction: 5 % x grade (or `enforcer coldwar force`), then Status_Ice / Status_Amp on it."""
    key = (path, kind)
    if key in _state["rolled"]:
        return
    _state["rolled"][key] = time.monotonic()
    g = _grade(pc, COLD_WAR)
    chance = COLD_WAR_PER_GRADE * g
    forced = _state["force"]
    r = random.random()
    hit = forced or (g > 0 and r < chance)
    element = kind.rsplit("_", 1)[-1]
    log_it = forced or key in _state["watched"]
    _state["watched"].discard(key)
    if source == "scan" and _state["watch"] > 0:      # one the hook did not see: counts as an application too
        _state["watch"] -= 1
        log_it = True
        _watch_log(f"status {STATUSES[kind]} on {target.Name} [{target.Class.Name}] seen by the scan only "
                   f"(the ApplyStatusEffect hook did not queue it)")
    if log_it:
        _watch_log(f"roll ({source}) {element} on {target.Name}: grade {g}, chance {chance:.0%}, rolled {r:.2f}"
                   + (" FORCED" if forced else "") + (" -> proc" if hit else " -> no proc"))
    if not hit:
        return
    if forced:
        _state["force"] = False
    mode = cold_war_mode()
    definition = _find("StatusEffectDefinition", ICE if mode == "cryo" else ICE_STAND_IN)
    _apply(target, pc, definition)
    kind_name = "STATUS_EFFECT_Amp" if mode == "slag" else None
    took = "?"
    try:
        if kind_name is not None:
            took = bool(target.StatusEffectComp.IsAffectedWithStatusEffectType(
                getattr(unrealsdk.find_enum("EStatusEffectType"), kind_name)))
        elif definition is not None:
            took = any(a.StatusEffectDefinition == definition for a in target.StatusEffectComp.ActiveStatusEffects)
    except Exception:  # noqa: BLE001
        pass
    character.detail(f"elements: Cold War proc on {target.Name} ({element}, {source}, mode {mode}): "
                     f"{definition.Name if definition else 'no status definition'} applied, affected {took}")


def watch(n: int) -> str:
    """`enforcer coldwar [n]`: log the next n status applications he causes and the rolls."""
    _state["watch"] = max(0, n)
    pc = get_pc()
    g = _grade(pc, COLD_WAR) if pc is not None else 0
    return (f"coldwar: watching the next {n} status applications he causes; Cold War grade {g} "
            f"({COLD_WAR_PER_GRADE * g:.0%} a new Ignite/Shock/Corrode), mode {cold_war_mode()} "
            f"(cryo mod enabled {_cryo_enabled()})")


def force() -> str:
    """`enforcer coldwar force`: the next qualifying status always procs (a test: even with no points in it)."""
    _state["force"] = True
    return (f"coldwar: the next new Ignite/Shock/Corrode he puts on an enemy procs Cold War "
            f"(mode {cold_war_mode()}: {'freeze' if cold_war_mode() == 'cryo' else 'slag'})")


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
    comp = getattr(pc.Pawn, "StatusEffectComp", None)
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
        for source, path, kind in queue:
            target = _find("WillowPawn", path)
            if target is None or target.GetHealth() <= 0:
                continue
            _roll(pc, target, path, kind, source)
        now = time.monotonic()
        if now >= _state["scan_next"]:
            _state["scan_next"] = now + COLD_WAR_SCAN_EVERY
            if _state["watch"] > 0 or _state["force"] or _grade(pc, COLD_WAR) > 0:
                _scan(pc)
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
        affected = bool(pc.Pawn.StatusEffectComp.IsAffectedWithStatusEffectType(getattr(enum, name)))
    except Exception:  # noqa: BLE001
        pass
    return f"{kind} applied to Wilhelm (source {source.Name if source else 'none'}): affected {affected}"


HOOKS = [_status_applied]
