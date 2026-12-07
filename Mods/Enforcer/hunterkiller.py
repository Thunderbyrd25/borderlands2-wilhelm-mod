"""
Wolf's tree skills TPS ran from PersonalAssistActionSkill's script (Leon's tps_re_skills.md 3.1 / 3.4 / 3.5,
"RECREATE"); the skills and Wolf's AI graph are TPS's own in his package, only these drivers are here.

  Wolf low (IsLowEnoughToDie: health <= 2; his min health is held at 1 so he never dies outright, as TPS's script
    retires him instead, and BL2's Deathtrap skill would end on its pet's death, taking Saint with it):
      Scramble, first time this cast -> StartTime += Duration x min(0.25 + 0.05 g, elapsed fraction) and a new Wolf
        is thrown out (throw.py, his spawner only);
      always -> Wolf's own Behavior_SetAIFlag Desummon = True: his AI dives and explodes when Kill Switch armed him
        at spawn (KamaziActive, HealthMinValue 1: his own graph), else desummons.
  Skill end -> Desummon on Wolf (TPS DeactivateWolf; his own check comes up to 5 s later).
  Laser Guided -> on cast and on the press while active, the enemy nearest the crosshair gets TPS's LaserGuided_Target
    (+25 % damage received, x1.5 of that in UVHM; the previous one loses it), Wolf targets it, and its death adds 5 s
    to the skill. Any enemy WillowPawn can be painted, turrets (DeployableTurretActor) too, as TPS's SetAutoAimTarget
    takes any WillowPawn that passes the friendly-fire check (not vehicles: they are not WillowPawns).
"""
import math
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

HK = "GD_Enforcer_Skills.HunterKiller."
SCRAMBLE, LASER_GUIDED, LASER_TARGET, OMEGA = HK + "Scramble", HK + "LaserGuided", HK + "LaserGuided_Target", HK + "OmegaStrike"
KILL_SWITCH = HK + "KillSwitch"
DIGI_OUT_DELAY = 0.4            # into his desummon anim (TPS's StartDigistruct: 0.23-0.9 s)
ACTION_SKILL = "WilhelmCopy_GD_Tulip_Mechromancer_Skills.Action.Skill_DeathTrap"
DESUMMON = ("Behavior_SetAIFlag", "GD_Cork_PersonalAssistant.AI.WillowAIDef_PersonalAssistant."
                                  "AIBehaviorProviderDefinition_1.Behavior_SetAIFlag_260")
HEALTH_MIN = ("AttributeDefinition", "D_Attributes.HealthResourcePool.HealthMinValue")

# TPS's LaserGuided_Target scales ReceivedAmplifyDamageModifier, which BL2's damage never reads for gun hits (it
# stayed 1.0 with the skill active, 2026-10-09); BL2's own "takes more damage" (Zer0's DeathMark_Marked) scales
# these five, so the skill's one effect becomes five of the same (MT_Scale 0.25, TARGET_Self on the enemy's mind)
RECEIVED = tuple("D_Attributes.DamageSourceModifiers.Received" + k + "DamageModifier"
                 for k in ("Bullet", "Grenade", "Melee", "Rocket", "StatusEffect"))
AMPLIFY = ("AttributeDefinition", RECEIVED[0])
# TPS's value (LaserGuided_Target E0: MT_Scale BaseValueConstant 0.25), and its UVHM rule, read from TPS's exe
# (2026-10-13, 0.9.2 tester report "no UVHM buff"): the damage code multiplies by the target controller's
# ReceivedAmplifyDamageModifier (1.25 painted) and, when that is above 1.0001, by
# BalanceModifierDefinition.GetAmplifiedDamageMultiplier() first: the playthrough's BalanceModifiers[].
# AmplifiedDamageMultiplier from playthrough index 2 (UVHM) on, 1.0 below (TPS MainGameRefs BalanceMod_PT3: 1.5; BL2's
# own UVHM BalanceMod_PT3 in Gladiolus: 1.5, the same native, slag's x3). So TPS's UVHM paint is x1.875. BL2 applies
# it to ReceivedAmplifyDamageModifier only, and the paint lives on the five attributes above: their MT_Scale value is
# set to 1.25 x BL2's own GetAmplifiedDamageMultiplier() - 1 at each paint (0.25 / 0.875).
LASER_BASE = 0.25
AMP_THRESHOLD = 1.0001
PRESS_AFTER_CAST = 0.5
# Omega Strike: TPS fires each child missile once, in a direction its parent's graph works out from instance data that
# does not come through in BL2 (the missiles often missed, 2026-10-08). No homing in TPS either: the child is aimed once,
# here, the frame after it spawns, at the painted enemy or the enemy nearest it.
OMEGA_CHILD = "Projectile_OmegaStrike_Child"
OMEGA_RANGE = 3000.0
OMEGA_SPEED = 3500.0          # the press that casts is not a paint (only presses while he's out)
MARKER = "WilhelmCopy_FX_CO_Enforcer.Particles.PS_LaserGuided_Target"   # TPS: on the painted enemy (SnapZoom)
LOCK_SOUND = "Ak_Play_Cork_FX_Enforcer_LaserGuided_Lock"
LOW_HEALTH = 2.0
SCRAMBLE_BASE, SCRAMBLE_PER_GRADE = 0.25, 0.05
LASER_EXTRA_TIME = 5.0
PAINT_CONE = math.cos(math.radians(12.0))
PAINT_RANGE = 8000.0
PERIOD = 0.1
_state = {"next": 0.0, "respawned": False, "retired": set(), "painted": None, "marker": None, "logged": set(),
          "cast_at": 0.0, "wolf": None, "missiles": [], "aimed": 0}


def _log(msg: str) -> None:
    character.diag(f"hunterkiller: {msg}")


def _log_change_paint(msg: str) -> None:
    """Every paint miss (not once a session: 'F does nothing' reports need each press in the log), at most twice a
    second."""
    now = time.monotonic()
    if now >= _state.get("miss_log_at", 0.0):
        _state["miss_log_at"] = now + 0.5
        _log(msg)


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        _log(msg)


def _find(cls, path):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _grade(pc, path) -> int:
    d = _find("SkillDefinition", path)
    return int(pc.GetSkillGradeByDef(d)) if d is not None else 0


def _apply(behavior, ctx) -> None:
    behavior.ApplyBehaviorToContext(ContextObject=ctx, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                                    SelfObject=ctx, MyInstigatorObject=ctx, OtherEventParticipantObject=None,
                                    EventData=unrealsdk.make_struct("BehaviorParameters"))


def _wolf(pc):
    try:
        w = pc.Pawn.MyActionSkill.DeathTrap
        return w if w is not None and not w.bDeleteMe else None
    except Exception:  # noqa: BLE001
        return None


def _live_skill(pc):
    d = _find("SkillDefinition", ACTION_SKILL)
    if d is None:
        return None
    try:
        return pc.GetSkillManager().GetActiveSkillForInstigatorByDefinition(pc, d)
    except Exception:  # noqa: BLE001
        return None


def _add_time(pc, seconds: float) -> None:
    s = _live_skill(pc)
    if s is not None:
        s.StartTime = s.StartTime + seconds


def desummon(wolf, why: str) -> None:
    beh = _find(*DESUMMON)
    if beh is None or wolf is None:
        return
    try:
        _apply(beh, wolf)
        _log_once("desummon:" + why, f"Wolf desummoned ({why})")
        pc = get_pc()
        if pc is not None and _grade(pc, KILL_SWITCH) <= 0:
            _state["digi_out"] = (wolf._path_name(), time.monotonic() + DIGI_OUT_DELAY)
    except Exception:  # noqa: BLE001
        _log_once("desummon-fail", "Desummon failed: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- events
def on_wolf(pc, wolf) -> None:
    """A Wolf of his was bound (throw.py): he never dies outright (TPS retires him at <= 2 health). His shield comes
    from his balance's own enemy pool (the gate copies BL2's); its size is logged once."""
    try:
        _log_once("shield", f"Wolf's shield: {float(wolf.GetMaxShieldStrength()):.0f} max")
    except Exception:  # noqa: BLE001
        pass
    attr = _find(*HEALTH_MIN)
    if attr is None or wolf is None:
        return
    try:
        attr.SetAttributeBaseValue(ContextSource=wolf, BaseValue=1.0)
    except Exception:  # noqa: BLE001
        _log_once("min-fail", "Wolf's min health failed: " + traceback.format_exc().splitlines()[-1])


def on_cast(pc) -> None:
    """No paint here: the user's call (2026-10-09) is a press while Wolf and Saint are out, not the casting press."""
    _state.update(respawned=False, retired=set(), cast_at=time.monotonic())


def on_end(pc) -> None:
    desummon(_wolf(pc), "skill end")
    _unpaint()


# ---------------------------------------------------------------- Wolf low: Scramble / Kill Switch
def _wolf_low(pc, w) -> None:
    key = w.Name
    if key in _state["retired"]:
        return
    _state["retired"].add(key)
    g = _grade(pc, SCRAMBLE)
    if g > 0 and not _state["respawned"]:
        _state["respawned"] = True
        value = SCRAMBLE_BASE + SCRAMBLE_PER_GRADE * g
        s = _live_skill(pc)
        if s is not None:
            frac = max(0.0, min(1.0, float(pc.ActionSkillTime)))
            back = float(s.Duration) * min(value, frac)
            s.StartTime = s.StartTime + back
            _log_once("scramble", f"Scramble: {back:.1f} s back ({value:g} of the duration, elapsed {frac:.2f})")
        try:
            pc.Pawn.MyActionSkill.DeathTrap = None      # the slot is the new Wolf's (throw.py binds him)
        except Exception:  # noqa: BLE001
            pass
        from . import throw
        throw.schedule(wolf_only=True)
    desummon(w, "low health")


# ---------------------------------------------------------------- Laser Guided
def _aim(pc):
    r = pc.Rotation
    p, y = r.Pitch * math.pi / 32768.0, r.Yaw * math.pi / 32768.0
    return (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p))


def _is_a(obj, class_name: str) -> bool:
    c = obj.Class
    while c is not None:
        if c.Name == class_name:
            return True
        c = c.SuperField
    return False


def _paintable(p, me) -> bool:
    """TPS's SetAutoAimTarget: any WillowPawn that is not a player and passes the friendly-fire check (WillowAIPawn,
    DeployableTurretActor turrets, WillowAICranePawn...). Only `WillowAIPawn` itself passed before 0.9.2."""
    return (p != me and not p.bDeleteMe and _is_a(p, "WillowPawn") and not _is_a(p, "WillowPlayerPawn")
            and p.GetHealth() > 0 and me.IsEnemy(p))


def _eye(pc, me):
    """The camera's location (the crosshair's ray starts there, not at his pawn's middle), else his pawn's."""
    try:
        cam = pc.PlayerCamera
        if cam is not None:
            loc = cam.CameraCache.POV.Location
            if loc.X or loc.Y or loc.Z:
                return loc
    except Exception:  # noqa: BLE001
        pass
    return me.Location


def _size(p) -> float:
    try:
        c = p.CylinderComponent
        return max(float(c.CollisionRadius), float(c.CollisionHeight) * 0.6)
    except Exception:  # noqa: BLE001
        return 0.0


def _pick_target(pc):
    """The enemy the crosshair is on: the smallest miss of the aim ray, a miss inside an enemy's own collision size
    counting as on him (big enemies close up fell outside a fixed cone measured to their middle), else within
    PAINT_CONE of the ray. From the camera, as the crosshair is (it was from his pawn's middle)."""
    me = pc.Pawn
    if me is None:
        return None
    eye = _eye(pc, me)
    f = _aim(pc)
    best, best_score = None, None
    p = pc.WorldInfo.PawnList
    while p is not None:
        try:
            if _paintable(p, me):
                d = (p.Location.X - eye.X, p.Location.Y - eye.Y, p.Location.Z - eye.Z)
                n = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)
                along = d[0] * f[0] + d[1] * f[1] + d[2] * f[2]
                if 0 < n <= PAINT_RANGE and along > 0:
                    miss = math.sqrt(max(0.0, n * n - along * along))
                    on_him = miss <= _size(p)
                    if on_him or along / n > PAINT_CONE:
                        score = (0 if on_him else 1, miss / n if not on_him else n)
                        if best_score is None or score < best_score:
                            best, best_score = p, score
        except Exception:  # noqa: BLE001
            pass
        p = p.NextPawn
    return best


def _marker_off() -> None:
    path = _state.get("marker")
    _state["marker"] = None
    comp = _find("ParticleSystemComponent", path) if path else None
    if comp is not None and comp.Template is not None and comp.Template.Name == MARKER.rsplit(".", 1)[-1]:
        try:
            comp.DeactivateSystem()
        except Exception:  # noqa: BLE001
            pass


def _marker_on(t) -> None:
    _marker_off()
    ps = _find("ParticleSystem", MARKER)
    if ps is None:
        _log_once("nomarker", f"{MARKER} not resident: the painted enemy has no marker")
        return
    try:
        comp = t.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=ps, SpawnLocation=_above(t),
                                                      SpawnRotation=t.Rotation)
        if comp is not None:
            _state["marker"] = comp._path_name()
        from . import saint
        saint._play(t, LOCK_SOUND)
    except Exception:  # noqa: BLE001
        _log_once("marker-fail", "marker failed: " + traceback.format_exc().splitlines()[-1])


def _above(t):
    h = 0.0
    try:
        h = float(t.CylinderComponent.CollisionHeight)
    except Exception:  # noqa: BLE001
        pass
    L = t.Location
    return unrealsdk.make_struct("Vector", X=L.X, Y=L.Y, Z=L.Z + h * 0.6)


def _amplify(ctrl) -> str:
    attr = _find(*AMPLIFY)
    if attr is None or ctrl is None:
        return "?"
    try:
        return repr(attr.GetValue(ctrl))
    except Exception:  # noqa: BLE001
        return "unreadable: " + traceback.format_exc().splitlines()[-1]


def _painted_pawn():
    path = _state.get("painted")
    if not path:
        return None
    try:
        return unrealsdk.find_object("WillowPawn", path)
    except ValueError:
        return None


def _unpaint() -> None:
    _marker_off()
    path = _state.get("painted")
    _state["painted"] = None
    if not path:
        return
    try:
        t = unrealsdk.find_object("WillowPawn", path)
    except ValueError:
        t = None
    d = _find("SkillDefinition", LASER_TARGET)
    pc = get_pc()
    if t is not None and d is not None and t.Controller is not None and pc is not None:
        try:
            pc.GetSkillManager().DeactivateSkill(SkillInstigator=t.Controller, Definition=d)
        except Exception:  # noqa: BLE001
            pass


def amp_multiplier() -> float:
    """BL2's BalanceModifierDefinition.GetAmplifiedDamageMultiplier (static native): 1.5 in UVHM, else 1.0."""
    try:
        cdo = unrealsdk.find_class("BalanceModifierDefinition").ClassDefaultObject
        r = cdo.GetAmplifiedDamageMultiplier()
        return float(r[0] if isinstance(r, tuple) else r)
    except Exception:  # noqa: BLE001
        _log_once("amp-fail", "GetAmplifiedDamageMultiplier failed: " + traceback.format_exc().splitlines()[-1])
        return 1.0


def laser_multiplier() -> float:
    """The painted enemy's damage taken, as TPS's damage code works it out (AMPLIFY's comment)."""
    amp = 1.0 + LASER_BASE
    return amp * amp_multiplier() if amp > AMP_THRESHOLD else amp


def _bl2_effects(d, value: float) -> None:
    """LaserGuided_Target's effect onto BL2's five received-damage attributes, MT_Scale `value` (the definition keeps
    the five for the game; the value is set again whenever it changes, e.g. after a playthrough change)."""
    effects = list(d.SkillEffectDefinitions)
    names = [str(e.AttributeToModify.Name) if e.AttributeToModify is not None else "None" for e in effects]
    if not effects:
        return
    if names == [p.rsplit(".", 1)[1] for p in RECEIVED] and             all(abs(float(e.BaseModifierValue.BaseValueConstant) - value) < 1e-6 for e in effects):
        return
    _log_once("effects-before", f"LaserGuided_Target effects before: {names}")
    src = effects[0]
    out = []
    for path in RECEIVED:
        attr = _find("AttributeDefinition", path)
        if attr is None:
            continue
        e = unrealsdk.make_struct("SkillEffectData")
        for f in ("bIncludeDuelingTargets", "bIncludeSelfAsTarget", "bOnlyEffectTargetsInRange",
                  "bExcludeNonPlayerCharacters", "EffectTarget", "TargetInstanceDataName", "TargetCriteria",
                  "ModifierType", "GradeToStartApplyingEffect", "PerGradeUpgradeInterval", "PerGradeUpgrade"):
            setattr(e, f, getattr(src, f))
        e.BaseModifierValue = unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=value,
                                                    BaseValueAttribute=None, InitializationDefinition=None,
                                                    BaseValueScaleConstant=1.0)
        e.AttributeToModify = attr
        out.append(e)
    d.SkillEffectDefinitions = out
    _log(f"LaserGuided_Target: effect on BL2's {len(out)} received-damage attributes, MT_Scale {value:g}")


def _paint(pc) -> None:
    t = _pick_target(pc)
    if t is None:
        _log_change_paint("Laser Guided: no enemy under or within 12 degrees of the crosshair")
        return
    if _state.get("painted") == t._path_name():
        return
    _unpaint()
    if _grade(pc, LASER_GUIDED) > 0:
        d = _find("SkillDefinition", LASER_TARGET)
        if d is not None and t.Controller is None:
            _log_once("nocontroller", f"Laser Guided: {t.Name} ({t.Class.Name}) has no controller: marked, no damage bonus")
        if d is not None and t.Controller is not None:
            mgr = pc.GetSkillManager()
            _bl2_effects(d, laser_multiplier() - 1.0)
            before = _amplify(t.Controller)
            ok = mgr.ActivateSkill(Definition=d, SkillInstigator=t.Controller, SkillGrade=1)
            _state["painted"] = t._path_name()
            _marker_on(t)
            _log(f"Laser Guided: {t.Name} painted (effects "
                 f"{[str(e.AttributeToModify.Name) if e.AttributeToModify else None for e in d.SkillEffectDefinitions]}, "
                 f"activate {ok}, active "
                 f"{mgr.IsSkillActive(SkillInstigator=t.Controller, Definition=d)}, amplify {before} -> "
                 f"{_amplify(t.Controller)})")
    w = _wolf(pc)
    if w is not None:
        _focus(w, t)


def _focus(w, t) -> None:
    """Wolf onto the painted enemy (TPS: AIComponent.AddTarget(t).BonusPriority 100, SetScriptedTarget). Which object
    carries them in BL2 is probed once and logged."""
    holders = []
    for get in (lambda: w.Controller, lambda: w.AIComponent, lambda: w.Controller.AIComponent,
                lambda: w.Controller.MyWillowMind, lambda: w.MyWillowMind):
        try:
            h = get()
        except Exception:  # noqa: BLE001
            h = None
        if h is not None:
            holders.append(h)
    done = []
    for h in holders:
        if "add" not in done and hasattr(h, "AddTarget"):
            try:
                rec = h.AddTarget(t)
                try:
                    rec.BonusPriority = 100.0
                except Exception:  # noqa: BLE001
                    pass
                done.append("add")
                _log_once("focus-add", f"Wolf's focus: AddTarget on {h.Class.Name}")
            except Exception:  # noqa: BLE001
                _log_once("focus-add-fail", f"AddTarget on {h.Class.Name} failed: "
                          + traceback.format_exc().splitlines()[-1])
        if "scripted" not in done and hasattr(h, "SetScriptedTarget"):
            try:
                h.SetScriptedTarget(t)
                done.append("scripted")
                _log_once("focus-scripted", f"Wolf's focus: SetScriptedTarget on {h.Class.Name}")
            except Exception:  # noqa: BLE001
                _log_once("focus-scripted-fail", f"SetScriptedTarget on {h.Class.Name} failed: "
                          + traceback.format_exc().splitlines()[-1])
    if not done:
        _log_once("focus-none", "Wolf's focus: no AddTarget / SetScriptedTarget on "
                  + ", ".join(h.Class.Name for h in holders))


@hook("WillowGame.WillowPlayerController:StartActionSkillActiveAbility", Type.PRE,
      hook_identifier="wilhelm_hk_repaint")
def _press(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The action key while his skill runs: Laser Guided paints again (TPS StartActionSkillActiveAbility)."""
    try:
        if not character.is_wilhelm(obj) or _grade(obj, LASER_GUIDED) <= 0:
            return
        if _live_skill(obj) is None or time.monotonic() - _state["cast_at"] < PRESS_AFTER_CAST:
            return                                          # the casting press itself
        from . import recall
        if recall.defer_tap(obj):
            return              # the key is still down: a tap paints on release, a hold recalls (recall.py)
        _paint(obj)
    except Exception:  # noqa: BLE001
        _log_once("press-fail", "repaint failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowAIPawn:Died", Type.PRE, hook_identifier="wilhelm_hk_painted_died")
def _died(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The painted enemy dies: +5 s to his skill (LaserGuided_Target's kill event, a stub in BL2)."""
    try:
        if _state.get("painted") and obj._path_name() == _state["painted"]:
            _painted_died("Died")
    except Exception:  # noqa: BLE001
        pass


def paint_tap(pc) -> None:
    """recall.py: the action key went up before the hold time, so the press was a tap: Laser Guided's paint. Every tap
    paints from here, not only one BL2 also passed to StartActionSkillActiveAbility: BL2 gates that call by Gaige's
    action skill's own active-ability rules (TPS's are open), and a player found F did nothing at all while others
    found it missed now and then (0.9.2 reports, 2026-10-14)."""
    try:
        if time.monotonic() - _state["cast_at"] < PRESS_AFTER_CAST:
            return
        if _live_skill(pc) is not None and _grade(pc, LASER_GUIDED) > 0:
            _paint(pc)
    except Exception:  # noqa: BLE001
        _log_once("press-fail", "repaint failed: " + traceback.format_exc().splitlines()[-1])


def frame(pc) -> None:
    """From body's PlayerTick: the painted enemy's marker, and Wolf's low-health check (10 times a second)."""
    try:
        _track_painted()
    except Exception:  # noqa: BLE001
        _log_once("track-fail", "painted tracking failed: " + traceback.format_exc().splitlines()[-1])
    from . import saint
    saint.digi_out_tick()
    pending = _state.get("digi_out")
    if pending and time.monotonic() >= pending[1]:
        _state["digi_out"] = None
        try:
            w = _find("WillowAIPawn", pending[0])
            if w is not None and not w.bDeleteMe:
                from . import saint
                _log_once("digi-out", saint.digistruct_out(w))
        except Exception:  # noqa: BLE001
            _log_once("digi-out-fail", "digistruct-out failed: " + traceback.format_exc().splitlines()[-1])
    if _state.get("rockets"):
        try:
            _rocket_tick()
        except Exception:  # noqa: BLE001
            _state["rockets"] = {}
            _log_once("rocket-fail", "rocket proximity failed: " + traceback.format_exc().splitlines()[-1])
    if _state["missiles"]:
        try:
            _aim_missiles(pc)
        except Exception:  # noqa: BLE001
            _state["missiles"] = []
            _log_once("omega-fail", "Omega Strike aim failed: " + traceback.format_exc().splitlines()[-1])
    now = time.monotonic()
    if now < _state["next"]:
        return
    _state["next"] = now + PERIOD
    try:
        if not character.is_wilhelm(pc) or float(pc.ActionSkillTime) < 0:
            _state["wolf"] = _state["wolf_name"] = None
            return
        w = _wolf(pc)
        _state["wolf"] = w._path_name() if w is not None else None
        _state["wolf_name"] = w.Name if w is not None else None
        if w is not None and float(w.GetHealth()) <= LOW_HEALTH:
            _wolf_low(pc, w)
    except Exception:  # noqa: BLE001
        _log_once("frame-fail", "Wolf check failed: " + traceback.format_exc().splitlines()[-1])


def hurt_wolf(pc) -> str:
    """Console test (`enforcer hurtwolf`): Wolf to 1 health, as if shot down (Scramble / Kill Switch)."""
    w = _wolf(pc)
    if w is None:
        return "no Wolf out"
    w.SetHealth(1.0)
    return f"Wolf {w.Name} at {float(w.GetHealth()):g} health"


def _painted_died(how: str) -> None:
    _marker_off()
    _state["painted"] = None
    pc = get_pc()
    if pc is not None and character.is_wilhelm(pc) and float(pc.ActionSkillTime) >= 0:
        _add_time(pc, LASER_EXTRA_TIME)
        _log(f"painted enemy killed ({how}): +{LASER_EXTRA_TIME:g} s")


def _track_painted() -> None:
    """Every frame: the marker follows the painted enemy; his death (if the Died hook missed it) adds the time."""
    if not _state.get("painted"):
        return
    t = _painted_pawn()
    if t is None or t.bDeleteMe or float(t.GetHealth()) <= 0:
        _painted_died("health check")
        return
    path = _state.get("marker")
    comp = _find("ParticleSystemComponent", path) if path else None
    if comp is not None:
        comp.SetTranslation(_above(t))


def projectile_spawned(obj) -> None:
    """Wolf's projectiles as they spawn (only while he is out; body's one WillowProjectile.PostBeginPlay hook): aimed
    next frame, once the spawn node set them off. Every projectile in the level comes through: the instigator's name
    first, its path only on a match (2026-10-11 audit)."""
    name = _state.get("wolf_name")
    if not name:
        return
    try:
        inst = obj.Instigator
        if inst is not None and inst.Name == name and inst._path_name() == _state.get("wolf"):
            _state["missiles"].append(obj._path_name())
            if len(_state["missiles"]) > 64:
                del _state["missiles"][:-64]
    except Exception:  # noqa: BLE001
        pass


def _nearest_enemy(pc, L, limit):
    me = pc.Pawn
    best, best_d = None, limit * limit
    p = pc.WorldInfo.PawnList
    while p is not None:
        try:
            if _paintable(p, me):
                d = (p.Location.X - L.X) ** 2 + (p.Location.Y - L.Y) ** 2 + (p.Location.Z - L.Z) ** 2
                if d < best_d:
                    best, best_d = p, d
        except Exception:  # noqa: BLE001
            pass
        p = p.NextPawn
    return best


# Wolf's rockets (AirPower_Projectile, and _Corrosive with Hunter-Killer's), as TPS sets them off (2026-11-01 reports:
# "Wolf's shots hitting but dealing no damage" on stalkers and crouching marauders; "Wolf feels weak"). Their graph:
# OnCloseToTarget / OnHitDamagableObject -> CauseDamage_53 (the projectile's own damage, Init_ProjectileDamage at its
# level) and Detonate; OnHitTheWorld -> CauseDamage_52, a flat 56.96. TPS raises OnCloseToTarget natively every tick
# (UProjectileDefinition::OnCloseToTarget, from AWillowProjectile's tick: tps_re_wolf.md Q3) once the rocket's
# collision cylinder overlaps its homing target's; BL2 has no such native, so a rocket that grazed a small or crouching
# target flew on into the floor beside it for 57 damage. Here, every frame: TPS's test, then its event, raised on the
# rocket's own graph (the Jack mod's Delegation bolts, the same call).
ROCKET = "AirPower_Projectile"
ROCKET_LIFE = 6.0                       # s: MaxLifespan 5.0, then forgotten


def _extent(actor):
    """(radius, half height) of an actor's collision cylinder (TPS 0x660a70: its CylinderComponent), else zeros."""
    try:
        c = actor.CylinderComponent
        if c is not None:
            return float(c.CollisionRadius), float(c.CollisionHeight)
    except Exception:  # noqa: BLE001
        pass
    return 0.0, 0.0


def _rocket_tick() -> None:
    now = time.monotonic()
    rockets = _state["rockets"]
    for path, seen in list(rockets.items()):
        t0, prev = seen if isinstance(seen, tuple) else (seen, None)
        proj = _find("WillowProjectile", path)
        if proj is None or proj.bDeleteMe or now - t0 > ROCKET_LIFE:
            rockets.pop(path, None)
            continue
        L = proj.Location
        cur = (L.X, L.Y, L.Z)
        rockets[path] = (t0, cur)
        target = proj.HomingActor
        if target is None or target.bDeleteMe:
            continue
        T = target.Location
        # TPS tests the rocket where its tick leaves it; at 2500 u/s that is ~40 u a frame here, so the point of this
        # frame's path nearest the target is tested (a small target was skipped between two frames otherwise)
        a = _nearest_on_segment(prev or cur, cur, (T.X, T.Y, T.Z))
        pr, ph = _extent(proj)
        tr, th = _extent(target)
        if abs(T.Z - a[2]) <= ph + th and (T.X - a[0]) ** 2 + (T.Y - a[1]) ** 2 <= (pr + tr) ** 2:
            rockets.pop(path, None)
            _rocket_close(proj, target)


def _nearest_on_segment(p, q, t):
    d = (q[0] - p[0], q[1] - p[1], q[2] - p[2])
    dd = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
    if dd <= 0.0:
        return q
    k = max(0.0, min(1.0, ((t[0] - p[0]) * d[0] + (t[1] - p[1]) * d[1] + (t[2] - p[2]) * d[2]) / dd))
    return (p[0] + d[0] * k, p[1] + d[1] * k, p[2] + d[2] * k)


def _rocket_close(proj, target) -> None:
    """TPS's OnCloseToTarget(ConsumerHandle, Target) on the rocket's graph: its damage and detonation."""
    try:
        kernel = unrealsdk.find_class("BehaviorKernel").ClassDefaultObject
        param = unrealsdk.make_struct("BehaviorVariableValue", VariableType=5, ObjectValue=target)
        kernel.ActivateBehaviorEventFromScript(ConsumerHandle=proj.GetBehaviorConsumerHandle(),
                                               ProviderDefinition=proj.Definition.BehaviorProviderDefinition,
                                               EventName="OnCloseToTarget", EventOutputToActivate=0, Parameters=[param])
        n = _state.get("rocket_hits", 0) + 1
        _state["rocket_hits"] = n
        if n <= 4:
            wolf = proj.Instigator
            _log(f"rocket {proj.Name} close to {target.Name}: OnCloseToTarget raised (damage {float(proj.Damage):.0f}, "
                 f"level {int(proj.ExpLevel)}; Wolf level {int(wolf.GetExpLevel()) if wolf is not None else '?'}; "
                 f"target health {float(target.GetHealth()):.0f} of {float(target.GetMaxHealth()):.0f}; #{n})")
    except Exception:  # noqa: BLE001
        _log_once("rocket-close", "OnCloseToTarget failed: " + traceback.format_exc().splitlines()[-1])


def _child_damage(m, d, level: int) -> float:
    """The child's Damage (x Init_ProjectileDamage: Multiplier x Level ^ ProjectileLevel, min its range's MinValue) at
    `level`, by parts: the formula's Power reads the projectile's own level."""
    from . import oplevel
    data = d.Damage
    init = data.InitializationDefinition
    if init is None:
        return 0.0
    f = init.ValueFormula
    value = oplevel._eval(f.Multiplier, m) * oplevel._eval(f.Level, m) ** float(level)
    try:
        value = max(value, oplevel._eval(init.RangeRestriction.MinValue, m))
    except Exception:  # noqa: BLE001
        pass
    return value * float(data.BaseValueScaleConstant)


def _level_child(m, d) -> None:
    """Omega Strike's children are spawned by their parent missile's graph, and BL2 gives them no level of Wolf's:
    their Init_ProjectileDamage (8 x 1.13 ^ ProjectileLevel) came out at a low level's value, 52 a hit on a level 70
    UVHM bullymong (0.9.2 report, 2026-10-14). Each child takes Wolf's level (his own, OP included) and the damage of
    that level, as his other missiles do."""
    wolf = m.Instigator
    if wolf is None:
        return
    level = int(wolf.GetExpLevel())
    had_level, had = int(m.ExpLevel), float(m.Damage)
    if had_level >= level:
        return
    want = _child_damage(m, d, level)
    m.ExpLevel = level
    if want > had:
        m.Damage = want
    _state["levelled"] = _state.get("levelled", 0) + 1
    if _state["levelled"] <= 4:
        _log(f"Omega Strike: child at level {had_level}, damage {had:.0f} -> level {level}, damage {float(m.Damage):.0f}")


def _aim_missiles(pc) -> None:
    paths, _state["missiles"] = _state["missiles"], []
    for path in paths:
        m = _find("WillowProjectile", path)
        if m is None or m.bDeleteMe:
            continue
        d = m.Definition
        if d is not None:
            kinds = _state.setdefault("kinds", set())
            if d.Name not in kinds:
                kinds.add(d.Name)
                _log(f"Wolf fires {d.Name} (level {int(m.ExpLevel)}, damage {float(m.Damage):.0f}, homing on "
                     f"{m.HomingActor.Name if m.HomingActor is not None else None})")
        if d is not None and d.Name.startswith(ROCKET):
            _state.setdefault("rockets", {})[path] = time.monotonic()
            _state["tracked"] = _state.get("tracked", 0) + 1
            if _state["tracked"] in (1, 10, 50):
                _log(f"rocket proximity: {_state['tracked']} rocket(s) tracked so far")
            continue
        if d is None or d.Name != OMEGA_CHILD:
            continue
        try:
            _level_child(m, d)
        except Exception:  # noqa: BLE001
            _log_once("omega-level-fail", "Omega Strike child level failed: " + traceback.format_exc().splitlines()[-1])
        L = m.Location
        t = _painted_pawn()
        if t is None or float(t.GetHealth()) <= 0:
            t = _nearest_enemy(pc, L, OMEGA_RANGE)
        if t is None:
            continue
        T = t.Location
        v = (T.X - L.X, T.Y - L.Y, T.Z - L.Z)
        n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
        old = m.Velocity
        speed = math.sqrt(old.X ** 2 + old.Y ** 2 + old.Z ** 2) or OMEGA_SPEED
        m.Velocity = unrealsdk.make_struct("Vector", X=v[0] / n * speed, Y=v[1] / n * speed, Z=v[2] / n * speed)
        pitch = math.atan2(v[2], math.hypot(v[0], v[1]))
        yaw = math.atan2(v[1], v[0])
        m.Rotation = unrealsdk.make_struct("Rotator", Pitch=int(pitch * 32768 / math.pi) & 0xFFFF,
                                           Yaw=int(yaw * 32768 / math.pi) & 0xFFFF, Roll=0)
        _state["aimed"] += 1
        if _state["aimed"] <= 4:
            on = (old.X * v[0] + old.Y * v[1] + old.Z * v[2]) / (n * speed)
            _log(f"Omega Strike: child aimed at {t.Name} ({n:.0f} u; it was {math.degrees(math.acos(max(-1, min(1, on)))):.0f} "
                 f"degrees off)")


HOOKS = [_press, _died]
