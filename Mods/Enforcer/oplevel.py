"""
Overpower (OP) levels and his numbers (tester report, 0.9.2: "check OP level scaling of things on Wilhelm").

BL2's rules, read from its script and data (2026-10-13), and what each of his numbers does with them:
  - OP is WillowGameReplicationInfo.OverpowerLevelModifier. The player's ExpLevel stays at the level cap; his game
    stage goes above it (FrontendGFxMovie / OnSelectOverpowerLevel: GameStage = ExpLevel + OP).
  - A pet (Gaige's Deathtrap: PopulationFactoryBalancedAIPawn with bUseInstigatorLevel) takes its level from
    SetupBalancedPopulationActor: ExpLevel == level cap and GameStage > cap -> min(GetExpLevelForEquip, GetGameStage),
    else ExpLevel (pet_level below). Wolf comes out of his spawner's own factory of that class, bUseInstigatorLevel
    on, so he is levelled by the same native rule: his health, shield, rockets, Omega Strike and Kill Switch follow it.
    Saint is spawned from Python and took ExpLevel (no OP): he now takes pet_level as well (saint.py).
  - Player skill damage (Init_PlayerSkillDamage: BL2's own copies for Zer0's Unforeseen and Gaige's Interspersed
    Outburst, and TPS's for Power Fist x10, Kinetic Armor x2, Termination Protocols x10, our Death From Above x1)
    and melee (Init_PlayerMeleeDamageBase) read PlayerExperienceLevel = PRI.ExpLevel: no OP in BL2 or in TPS.
  - TPS's Vengeance Cannon is a weapon spawned at the player's GetGameStage (WillowPlayerPawn.SpawnAndGiveScriptedWeapon
    -> SpawnBalancedInventoryFromInventoryBalanceDefinition): its Init_WeaponDamage x 3.2 takes that level. Ours read
    the level of whatever gun he held; it now takes the effective level (cybercommando.py).
  - Percentages of max health / shield (Saint's heal, Zero Hour, Energize, Overcharge), times (Scramble, Laser
    Guided's +5 s) and resistances (Hazmat) have no level. Hazmat's spread burns with the held gun's status damage.

`enforcer op` prints all of it, to compare OP0 with OP10.
"""
import traceback

import unrealsdk

SKILL_DAMAGE = ("AttributeInitializationDefinition",
                "WilhelmCopy_GD_Balance_HealthAndDamage.HealthAndDamage.Init_PlayerSkillDamage")
WEAPON_DAMAGE = ("AttributeInitializationDefinition", "GD_Balance_HealthAndDamage.HealthAndDamage.Init_WeaponDamage")


def _find(cls, path):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _num(r) -> float:
    return float(r[0] if isinstance(r, tuple) else r)


def op_level(pc) -> int:
    try:
        return int(pc.WorldInfo.GRI.OverpowerLevelModifier)
    except Exception:  # noqa: BLE001
        return 0


def level_cap() -> int:
    return int(unrealsdk.find_class("WillowPlayerController").ClassDefaultObject.GetMaximumPossiblePlayerLevelCap())


def pet_level(pawn) -> int:
    """BL2's level for a pet of `pawn` (PopulationFactoryBalancedAIPawn.SetupBalancedPopulationActor, bUseInstigatorLevel)."""
    exp = int(pawn.GetExpLevel())
    try:
        stage, cap = int(pawn.GetGameStage()), level_cap()
        if exp == cap and stage > cap:
            return max(1, min(int(pawn.GetExpLevelForEquip()), stage))
    except Exception:  # noqa: BLE001
        pass
    return max(1, exp)


def _eval(data, ctx) -> float:
    ev = unrealsdk.find_class("AttributeInitializationDefinition").ClassDefaultObject
    return _num(ev.EvaluateInitializationData(InitializationData=data, ContextSource=ctx))


def _init_data(init, scale: float = 1.0):
    return unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=1.0, BaseValueAttribute=None,
                                 InitializationDefinition=init, BaseValueScaleConstant=scale)


def weapon_damage(pawn, level: int, scale: float = 1.0) -> float:
    """Init_WeaponDamage for a weapon of `level` (its formula: Multiplier x Level ^ WeaponLevel, Level = the universal
    balance scaler; min = its range's MinValue), x scale. Evaluated by parts: evaluating the definition on his pawn
    reads the HELD gun's level."""
    init = _find(*WEAPON_DAMAGE)
    if init is None or pawn is None:
        return 0.0
    f = init.ValueFormula
    value = _eval(f.Multiplier, pawn) * _eval(f.Level, pawn) ** float(level) + _eval(f.Offset, pawn)
    try:
        low = _eval(init.RangeRestriction.MinValue, pawn)
        value = max(value, low)
    except Exception:  # noqa: BLE001
        pass
    return value * scale


def skill_damage(pawn, scale: float = 1.0) -> float:
    init = _find(*SKILL_DAMAGE)
    if init is None or pawn is None:
        return 0.0
    return _eval(_init_data(init, scale), pawn)


def _held_gun_damage(pawn, scale: float) -> str:
    init = _find(*WEAPON_DAMAGE)
    if init is None or pawn is None:
        return "?"
    try:
        w = pawn.Weapon
        lvl = int(w.DefinitionData.ManufacturerGradeIndex) if w is not None else "none"
    except Exception:  # noqa: BLE001
        lvl = "?"
    return f"{_eval(_init_data(init, scale), pawn):.0f} (held gun level {lvl})"


def probe(pc) -> list:
    from . import cybercommando, hunterkiller, saint
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        return ["no pawn"]
    out = []
    try:
        exp, stage = int(pawn.GetExpLevel()), int(pawn.GetGameStage())
        try:
            equip = int(pawn.GetExpLevelForEquip())
        except Exception:  # noqa: BLE001
            equip = "?"
        eff = pet_level(pawn)
        out.append(f"level {exp}, OP {op_level(pc)}, level cap {level_cap()}, game stage {stage}, equip level {equip}, "
                   f"effective (pet) level {eff}, playthrough {int(pc.GetCurrentPlaythrough()) + 1}")
        sd = skill_damage(pawn)
        out.append(f"player skill damage (Init_PlayerSkillDamage, ExpLevel; no OP, as BL2's own): x1 {sd:.0f} "
                   f"(Death From Above / Meteor Slam), x2 {2 * sd:.0f} (Kinetic Armor), x10 {10 * sd:.0f} "
                   f"(Power Fist, Termination Protocols)")
        vc = weapon_damage(pawn, eff, cybercommando.VC_DAMAGE_SCALE)
        vs = weapon_damage(pawn, eff, cybercommando.VC_STATUS_SCALE)
        out.append(f"Vengeance Cannon (Init_WeaponDamage at level {eff}): {vc:.0f} a shot, status {vs:.0f}; "
                   f"before 0.9.2 (held gun's level): {_held_gun_damage(pawn, cybercommando.VC_DAMAGE_SCALE)}")
        out.append(f"Laser Guided: damage taken x{hunterkiller.laser_multiplier():.3f} "
                   f"(TPS amplify 1.25 x the playthrough's AmplifiedDamageMultiplier {hunterkiller.amp_multiplier():g})")
    except Exception:  # noqa: BLE001
        out.append("player: " + traceback.format_exc().splitlines()[-1])
    w = hunterkiller._wolf(pc)
    out.append("Wolf: " + (_pawn_line(w) if w is not None else "not out"))
    s = saint._current()
    out.append("Saint: " + (_pawn_line(s) if s is not None else "not out"))
    return out


def _pawn_line(p) -> str:
    try:
        return (f"{p.Name} level {int(p.GetExpLevel())}, game stage {int(p.GetGameStage())}, health "
                f"{float(p.GetHealth()):.0f}/{float(p.GetMaxHealth()):.0f}, shield {float(p.GetMaxShieldStrength()):.0f}")
    except Exception:  # noqa: BLE001
        return "unreadable: " + traceback.format_exc().splitlines()[-1]
