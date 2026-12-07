"""
Saint's tree skills TPS ran from places BL2 does not have (Leon's tps_re_skills.md 2.3 / 2.5 / 2.6, "RECREATE"): the
skills themselves are TPS's own definitions in his package, on BL2 attributes; only the drivers are here.

  Energize (Saint's IO graph in TPS): from Saint, 6.0 s after his +0.5 s check and then every 4.0 s while he is out,
    every player within 3000 u whose shield is not full gets Energize_TargetRegen (0.33 s of ShieldPassiveRegeneration
    = target ShieldMax x Att_Energize_ShieldRegenMultiplier_Target), that attribute first set to Wilhelm's 0.24 x grade;
    Saint's zap sound and his "Start_Energize" line.
  Overcharge (the action skill's graph): 2.5 s after the cast (1.2 + 1.3), Overcharge_Active (10 s) on every player
    within 3000 u of Wilhelm, Deactivate first.
  Zero Hour (Saint's Anim_ZeroHour + ZeroHour_HealingZone): at the skill's end, a zone at Wilhelm's feet for 12 s;
    every 0.5 s, every player within 450 u gets ZeroHour_TargetRegen (1 s, 8 % max health/s), Deactivate first.

Players are this world's player controllers with a pawn (co-op: the host runs the drivers for everyone).
"""
import math
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

SKILLS = "GD_Enforcer_Skills.Dreadnought."
ENERGIZE, ENERGIZE_REGEN = SKILLS + "Energize", SKILLS + "Energize_TargetRegen"
OVERCHARGE, OVERCHARGE_ACTIVE = SKILLS + "Overcharge", SKILLS + "Overcharge_Active"
ZERO_HOUR, ZERO_HOUR_REGEN = SKILLS + "ZeroHour", SKILLS + "ZeroHour_TargetRegen"
ENERGIZE_TARGET_ATTR = "GD_Enforcer_Skills.Misc.Att_Energize_ShieldRegenMultiplier_Target"
ENERGIZE_PER_GRADE = 0.24                 # Energize E1: Att_Energize_ShieldRegenMultiplier PostAdd 0.24 a grade
ENERGIZE_FIRST, ENERGIZE_EVERY, ENERGIZE_RANGE = 6.5, 4.0, 3000.0
OVERCHARGE_AT, OVERCHARGE_RANGE = 2.5, 3000.0
ZONE_SECONDS, ZONE_EVERY, ZONE_RANGE = 12.0, 0.5, 450.0
ENERGIZE_ZAP = "Ak_Play_Cork_FX_Enforcer_Energize_Zap_01"
ENERGIZE_LINE = "VOBD_PersonalAssistant_Start_Energize"
OVERCHARGE_LINE = "VOBD_PersonalAssistant_Start_OverCharge"
# their visuals (TPS: Saint's IO graph, Anim_Overcharge / Anim_ZeroHour graphs): particles and projectiles copied
# into his package (tools/wilhelm_gate.py), played from here
FX = "WilhelmCopy_FX_CO_Enforcer.Particles."
ENERGIZE_FLASH, OVERCHARGE_NOVA, ZERO_HOUR_BLAST = FX + "PS_Energize_Flash", FX + "PS_Overcharge_Nova", FX + "PS_ZeroHour_Explosion"
ENERGIZE_PROJECTILE = "GD_Enforcer_Skills.Projectiles.Energize_Projectile"
ZONE_PROJECTILE = "GD_Enforcer_Skills.Projectiles.ZeroHour_HealingZone"
ZONE_FIRE_PROJECTILE = "GD_Enforcer_Skills.Projectiles.ZeroHour_HealingZone_InitialFire"
# the zone's look, drawn here: TPS's projectile carries Part_ZeroHour_RegenRing (Scale 1.5) whose two emitters take
# their colour from instance parameters RingColor / PulseRingColor (DPM_Direct) that nothing in the ported data sets;
# the projectile's ring stayed invisible in BL2 (2026-10-09). The ring is spawned flat at his feet with them set;
# `enforcer zone r g b` tunes them live
RING = "GD_Enforcer_Skills.Particles.Part_ZeroHour_RegenRing"
RING_SCALE = 1.5
RING_COLOR = [4.0, 0.5, 0.4]
PULSE_COLOR = [6.0, 1.0, 0.8]
OVERCHARGE_SOUND = "Ak_Play_Cork_FX_Enforcer_Overcharge_Nova"
ZERO_HOUR_SOUND = "Ak_Play_Cork_FX_Enforcer_ZeroHour"
_state = {"cast": None, "energize_next": None, "overcharge_done": True, "zone": None, "logged": set()}


def _log(msg: str) -> None:
    character.diag(f"dreadnought: {msg}")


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


def _players(pc):
    """(controller, pawn) of every player in this world."""
    out = []
    c = pc.WorldInfo.ControllerList
    while c is not None:
        try:
            if c.Class.Name == "WillowPlayerController" and c.Pawn is not None and not c.Pawn.bDeleteMe:
                out.append((c, c.Pawn))
        except Exception:  # noqa: BLE001
            pass
        c = c.NextController
    return out


def _dist(a, b) -> float:
    return math.dist((a.X, a.Y, a.Z), (b.X, b.Y, b.Z))


def _restart(controller, path) -> bool:
    """Deactivate then activate a skill on a player (TPS's Deactivate + ActivateSkill pairs)."""
    d = _find("SkillDefinition", path)
    if d is None:
        return False
    manager = controller.GetSkillManager()
    try:
        manager.DeactivateSkill(SkillInstigator=controller, Definition=d)
    except Exception:  # noqa: BLE001
        pass
    manager.ActivateSkill(Definition=d, SkillInstigator=controller)
    return True


# ---------------------------------------------------------------- visuals
def _particle(actor, path: str, scale: float = 1.0, at=None) -> None:
    ps = _find("ParticleSystem", path)
    if ps is None or actor is None:
        _log_once("nofx:" + path, f"{path} not resident")
        return
    L = at if at is not None else actor.Location
    comp = actor.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=ps, SpawnLocation=L, SpawnRotation=actor.Rotation)
    if comp is not None and scale != 1.0:
        comp.SetScale(scale)


# One runtime behaviour per (source, kind), found again by path and reused (2026-10-11 audit: every cannon shot and
# Death From Above blast made a new uniquely named Behavior_SpawnProjectile under his pawn, kept for the whole map).
# construct_object over an existing name reinitialises it (memory: construct_object reinitialises), so it is looked
# up first; every field the call reads is set again on each use.
_behaviors: dict = {}           # (source path, name) -> the behaviour's path


def behavior(cls: str, source, name: str):
    key = (source._path_name(), name)
    path = _behaviors.get(key)
    beh = _find(cls, path) if path else None
    if beh is None:
        if len(_behaviors) > 32:
            _behaviors.clear()                  # sources of earlier maps / casts: their behaviours went with them
        beh = unrealsdk.construct_object(cls, source, name, 0, None)
        _behaviors[key] = beh._path_name()
    return beh


def _projectile(source, path: str, direction=None, offset=(0.0, 0.0, 0.0)) -> None:
    """One of his skill projectiles from `source` (the Jack mod's runtime Behavior_SpawnProjectile)."""
    pdef = _find("ProjectileDefinition", path)
    if pdef is None or source is None:
        _log_once("noproj:" + path, f"{path} not resident")
        return
    beh = behavior("Behavior_SpawnProjectile", source, "WilhelmSkillShot")
    beh.ProjectileDefinition = pdef
    beh.NumProjectiles = 1
    beh.RelativeLocation = unrealsdk.make_struct("Vector", X=offset[0], Y=offset[1], Z=offset[2])
    d = direction if direction is not None else (0.0, 0.0, 0.0)       # zero: the node's own direction
    beh.SpawnDirectionOverride = unrealsdk.make_struct("Vector", X=d[0], Y=d[1], Z=d[2])
    beh.ApplyBehaviorToContext(ContextObject=source, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                               SelfObject=source, MyInstigatorObject=source, OtherEventParticipantObject=None,
                               EventData=unrealsdk.make_struct("BehaviorParameters"))


def _projectile_at(source, path: str, at) -> None:
    """One projectile at a world point, in the source's facing (TPS's bLocationIsAbsolute spawn)."""
    pdef = _find("ProjectileDefinition", path)
    if pdef is None or source is None:
        _log_once("noproj:" + path, f"{path} not resident")
        return
    beh = behavior("Behavior_SpawnProjectile", source, "WilhelmSkillShot")
    beh.ProjectileDefinition = pdef
    beh.NumProjectiles = 1
    beh.bLocationIsAbsolute = True
    beh.RelativeLocation = unrealsdk.make_struct("Vector", X=at[0], Y=at[1], Z=at[2])
    beh.SpawnDirectionOverride = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
    beh.ApplyBehaviorToContext(ContextObject=source, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                               SelfObject=source, MyInstigatorObject=source, OtherEventParticipantObject=None,
                               EventData=unrealsdk.make_struct("BehaviorParameters"))


def ring_at(actor, at, seconds: float, color=None, pulse=None) -> str:
    """Zero Hour's ring at a world point, flat, for `seconds` (the frame tick turns it off)."""
    ps = _find("ParticleSystem", RING)
    if ps is None:
        return f"{RING} not resident"
    v = unrealsdk.make_struct("Vector", X=at[0], Y=at[1], Z=at[2])
    comp = actor.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=ps, SpawnLocation=v,
                                                      SpawnRotation=unrealsdk.make_struct("Rotator"))
    if comp is None:
        return "ring did not spawn"
    comp.SetScale(RING_SCALE)
    c, p = color or RING_COLOR, pulse or PULSE_COLOR
    comp.SetVectorParameter(ParameterName="RingColor", Param=unrealsdk.make_struct("Vector", X=c[0], Y=c[1], Z=c[2]))
    comp.SetVectorParameter(ParameterName="PulseRingColor",
                            Param=unrealsdk.make_struct("Vector", X=p[0], Y=p[1], Z=p[2]))
    _state["ring"] = (comp._path_name(), time.monotonic() + seconds)
    return f"ring at {at[0]:.0f} {at[1]:.0f} {at[2]:.0f}, colour {c}, pulse {p}, {seconds:g} s"


def _ring_tick(now) -> None:
    ring = _state.get("ring")
    if ring and now >= ring[1]:
        _state["ring"] = None
        comp = _find("ParticleSystemComponent", ring[0])
        if comp is not None and comp.Template is not None and comp.Template.Name == RING.rsplit(".", 1)[-1]:
            try:
                comp.DeactivateSystem()
            except Exception:  # noqa: BLE001
                pass


def _toward(a, b):
    d = (b.X - a.X, b.Y - a.Y, b.Z - a.Z)
    n = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) or 1.0
    return (d[0] / n, d[1] / n, d[2] / n)


# ---------------------------------------------------------------- events (from saint.py)
def on_cast(pc) -> None:
    """His action skill started (saint._started)."""
    now = time.monotonic()
    _state.update(cast=now, overcharge_done=_grade(pc, OVERCHARGE) <= 0, energize_next=None,
                  cast_pawn=pawn_key(_his_pawn(pc)))


def pawn_key(pawn):
    """A pawn told apart from a later one: its name and spawn time (a new level numbers its pawns from 0 again, so the
    name alone repeats across a save-quit)."""
    if pawn is None:
        return None
    try:
        return f"{pawn.Name}@{float(pawn.CreationTime):.3f}"
    except Exception:  # noqa: BLE001
        return pawn.Name


def _his_pawn(pc):
    """His own pawn, in a vehicle too (pc.Pawn is the car then)."""
    try:
        return pc.MyWillowPawn or pc.Pawn
    except Exception:  # noqa: BLE001
        return pc.Pawn


def _same_pawn(pc) -> bool:
    """The pawn that cast is the one here now. After a save-quit the skill's end is found by Saint's tick on the NEW
    pawn (quitting to the menu is no map change, so nothing reset it): Zero Hour's zone landed at his feet as he loaded
    in (2026-11-01 report). A new pawn means the cast belongs to the last session."""
    pawn = _his_pawn(pc)
    return pawn is not None and _state.get("cast_pawn") == pawn_key(pawn)


def on_saint(pc) -> None:
    """Saint appeared: Energize's clock starts (TPS: his IO graph, +0.5 s check, then a 6.0 s timer)."""
    if _grade(pc, ENERGIZE) > 0:
        _state["energize_next"] = time.monotonic() + ENERGIZE_FIRST


def on_end(pc) -> None:
    """His action skill ended (saint._ended): Zero Hour's zone at his feet."""
    same = _same_pawn(pc)
    _state.update(cast=None, energize_next=None, overcharge_done=True, cast_pawn=None)
    if _grade(pc, ZERO_HOUR) <= 0 or pc.Pawn is None:
        return
    if not same:
        _log_once("zh-stale", "Zero Hour skipped: the skill's end was found on a new pawn (a load, not its expiry)")
        return
    # TPS: Saint plays Anim_ZeroHour (1.47 s), and its end sets off the blast and the zone, then he is destroyed
    from . import saint
    s = saint._current()
    seconds = saint.play_move(s, "ZeroHour") if s is not None else 0.0
    if seconds > 0:
        L = s.Location
        _state["zero_hour_saint"] = (L.X, L.Y)
        saint.hold_for(seconds + 1.5)
        _state["zero_hour_at"] = time.monotonic() + seconds + ZERO_HOUR_CHECK
        return
    _zero_hour(pc)


ZERO_HOUR_CHECK = -0.05     # the blast as his spin ends (he froze for a 0.3 s check, user 2026-10-09)


def _zero_hour_after_anim(pc) -> None:
    """His spin is over: the blast, the streak, the zone under where he was, his exit."""
    _zero_hour(pc)


def _zero_hour(pc) -> None:
    """Zero Hour's blast on Saint and its zone on the ground under him; Saint leaves after it."""
    if pc.Pawn is None:
        return
    L = pc.Pawn.Location
    xy = _state.pop("zero_hour_saint", None) or (L.X, L.Y)
    _state["zone"] = {"at": (xy[0], xy[1], L.Z), "until": time.monotonic() + ZONE_SECONDS, "next": 0.0}
    s = None
    try:
        from . import saint
        s = saint._current()
        if s is not None:
            _particle(s, ZERO_HOUR_BLAST)
            saint._play(s, ZERO_HOUR_SOUND)
        # the zone's look: TPS's own ZeroHour_HealingZone projectile on the ground under Saint, level (it was fired
        # straight down: its ring stood on edge, "very hard to see", 2026-10-09), and the InitialFire streak from him
        # down to it (its TPS-only actor list is a stub: the healing is ours, above)
        half = float(pc.Pawn.CylinderComponent.CollisionHeight) if pc.Pawn.CylinderComponent is not None else 44.0
        ground = (L.X, L.Y, L.Z - half)
        _state["zone"]["at"] = (L.X, L.Y, L.Z)
        _log_once("ring", "Zero Hour " + ring_at(pc.Pawn, ground, ZONE_SECONDS))
        if s is not None:
            _projectile(s, ZONE_FIRE_PROJECTILE, _toward(s.Location, unrealsdk.make_struct(
                "Vector", X=ground[0], Y=ground[1], Z=ground[2])))
    except Exception:  # noqa: BLE001
        _log_once("zone-fx", "Zero Hour visuals failed: " + traceback.format_exc().splitlines()[-1])
    _log_once("zone", f"Zero Hour zone for {ZONE_SECONDS:g} s at his feet")
    try:
        from . import saint
        saint.remove_now("Zero Hour")
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- drivers
def _energize(pc) -> None:
    grade = _grade(pc, ENERGIZE)
    from . import saint
    s = saint._current()
    if grade <= 0 or s is None:
        return
    attr = _find("DesignerAttributeDefinition", ENERGIZE_TARGET_ATTR)
    value = ENERGIZE_PER_GRADE * grade
    hit = []
    for c, p in _players(pc):
        try:
            top = float(p.GetMaxShieldStrength())
            if top <= 0 or float(p.GetShieldStrength()) >= top or _dist(p.Location, s.Location) > ENERGIZE_RANGE:
                continue
            if attr is not None:
                for ctx in (p, c):
                    attr.SetAttributeBaseValue(ContextSource=ctx, BaseValue=value)
            if _restart(c, ENERGIZE_REGEN):
                hit.append(p.Name)
                _projectile(s, ENERGIZE_PROJECTILE, _toward(s.Location, p.Location))
        except Exception:  # noqa: BLE001
            _log_once("energize-fail", "Energize pulse failed: " + traceback.format_exc().splitlines()[-1])
    if hit:
        try:
            _particle(s, ENERGIZE_FLASH, 0.5)
            saint._play(s, ENERGIZE_ZAP)
            from . import voice
            voice.trigger(s, ENERGIZE_LINE)
        except Exception:  # noqa: BLE001
            pass
        _log_once("energize", f"Energize: {value:g} x max shield/s for 0.33 s on {hit}")


# (its sprite material MI_FX_Overcharge drew black squares on BL2's translucent master: the build moves it to the
# additive one with MI_FX_Bolt's compiled tail, tools/wilhelm_gate.py 9c2)


def _overcharge(pc) -> None:
    me = pc.Pawn
    hit = []
    for c, p in _players(pc):
        if me is not None and _dist(p.Location, me.Location) <= OVERCHARGE_RANGE and _restart(c, OVERCHARGE_ACTIVE):
            hit.append(p.Name)
    from . import saint, voice
    s = saint._current()
    if s is not None:
        try:
            _particle(s, OVERCHARGE_NOVA)
            _particle(s, OVERCHARGE_NOVA, 0.6)          # TPS: PS_Overcharge_Nova x2 on Saint
            saint.play_move(s, "Overcharge")
            saint._play(s, OVERCHARGE_SOUND)
            voice.trigger(s, OVERCHARGE_LINE)
        except Exception:  # noqa: BLE001
            pass
    _log_once("overcharge", f"Overcharge_Active on {hit}")


def _zone(pc, zone) -> None:
    hit = []
    at = unrealsdk.make_struct("Vector", X=zone["at"][0], Y=zone["at"][1], Z=zone["at"][2])
    for c, p in _players(pc):
        if _dist(p.Location, at) <= ZONE_RANGE and _restart(c, ZERO_HOUR_REGEN):
            hit.append(p.Name)
    if hit:
        _log_once("zone-tick", f"Zero Hour heals {hit}")


def frame(pc) -> None:
    """From body's PlayerTick: whichever driver is due (cheap when none is)."""
    if not character.is_wilhelm(pc):
        return
    now = time.monotonic()
    try:
        cast = _state["cast"]
        if cast is not None and not _state["overcharge_done"] and now >= cast + OVERCHARGE_AT:
            _state["overcharge_done"] = True
            _overcharge(pc)
        nxt = _state["energize_next"]
        if nxt is not None and now >= nxt:
            _state["energize_next"] = now + ENERGIZE_EVERY
            _energize(pc)
        _ring_tick(now)
        at = _state.get("zero_hour_at")
        if at is not None and now >= at:
            _state["zero_hour_at"] = None
            _zero_hour_after_anim(pc)
        zone = _state["zone"]
        if zone is not None:
            his = _his_pawn(pc)
            if zone.get("pawn") is None:
                zone["pawn"] = pawn_key(his)
            if now >= zone["until"] or (his is not None and zone["pawn"] != pawn_key(his)):
                # over, or left behind by a save-quit / a respawn (a zone in another session's world)
                _state["zone"] = None
            elif now >= zone["next"]:
                zone["next"] = now + ZONE_EVERY
                _zone(pc, zone)
    except Exception:  # noqa: BLE001
        _log_once("fail", "driver failed: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- Hard to Kill: no stacks from damage over time
# TPS (HardToKill_Stacks, read from TPS's GD_Enforcer_Streaming_SF 2026-10-11): one DamageEvents entry, SDE_DamagedByEnemy
# ('Direct Damage', OnDamagedByEnemy), whose EventConstraints[0].NotOfDamageTypeConstraints lists the five status types
# (DmgType_Incendiary/Ice/Shock/Corrosive/Bleed_Status): a stack for every enemy hit that is not a DoT tick. Its graph:
# 'Direct Damage' -> Behavior_CompareFloat_1 (stack count vs Att_HardToKill_MaxStacks) -> SimpleMath_4 (+1) and
# Deactivate / Activate HardToKill_Feedback (10 s, CustomStackCount Att_HardToKill_StackCount): each event adds a stack
# and restarts the 10 s. BL2's SkillDamagedEventConstraintData has no NotOfDamageTypeConstraints (the data fix threw
# AttributeError every second), so every burn / shock / corrode tick stacked.
# The gate: the graph's entry node is blocked when the damage behind the event is a DoT tick, so the event neither adds
# a stack nor restarts the timer, as TPS's constraint would. Damage itself is never touched (memory: hook out params vs
# by-value). The DoT test is BL2's damage source: a status tick arrives as WillowDmgSource_StatusEffect (the damage source
# names memory), from SkillDefinition.OnDamagedByEnemy's DamageSource when that call reaches Python, else from his own
# WillowPlayerPawn.TakeDamage, which the native skill event runs inside. The entry-node hook (every CompareFloat of every
# graph comes through it) is only enabled while Hard to Kill has a point (hard_to_kill_tick).
HARD_TO_KILL = SKILLS + "HardToKill"
HTK_STACKS = "HardToKill_Stacks"
HTK_ENTRY = "Behavior_CompareFloat_1"
STATUS_SOURCE = "WillowDmgSource_StatusEffect"
HTK_FRESH = 0.25
_htk = {"armed": False, "pawn": None, "stack": [], "last": None, "event": None, "blocked": 0, "passed": 0,
        "how": {}}


def hard_to_kill_tick(pc) -> None:
    """From cybercommando's 1 s tick (Wilhelm only): the gate armed while the skill has a point."""
    _htk["pawn"] = pc.Pawn.Name if pc.Pawn is not None else None
    armed = _grade(pc, HARD_TO_KILL) > 0
    if armed != _htk["armed"]:
        _set_gate(armed)


# Rapid Reinforcement's HUD icon showed twice (2026-10-13). It is the only kill skill of his whose data also sets
# TrackedSkillType = TRACKEDSKILL_Kill (1); Suppression, Hy-Z33 and every BL2 kill skill (Axton, Zer0, Salvador, Gaige)
# leave it at TRACKEDSKILL_Untracked. BL2 draws a kill skill's icon from its SkillType (SKILL_TYPE_Kill) and adds a
# tracked icon for its TrackedSkillType as well, where TPS's HUD shows one. Untracked, as BL2's kill skills: the kill-skill
# icon stays (it is the SkillType's), the effects are untouched (no behaviour graph: its BPD is empty, the kill
# activation is native).
RAPID_REINFORCEMENT = SKILLS + "RapidReinforcement"
UNTRACKED = 0                       # ETrackedSkillType.TRACKEDSKILL_Untracked, in both games


def keep_kill_icons() -> None:
    """From cybercommando's 1 s tick: one find a second until the definition is resident, then one property read."""
    d = _find("SkillDefinition", RAPID_REINFORCEMENT)
    if d is None:
        return
    try:
        if int(d.TrackedSkillType) != UNTRACKED:
            was = int(d.TrackedSkillType)
            d.TrackedSkillType = UNTRACKED
            _log_once("rr-untracked", f"Rapid Reinforcement: TrackedSkillType {was} -> Untracked (one kill-skill icon)")
    except Exception:  # noqa: BLE001
        _log_once("rr-fail", "Rapid Reinforcement icon fix failed: " + traceback.format_exc().splitlines()[-1])


def disarm() -> None:
    """Not Wilhelm any more, or the mod turned off."""
    if _htk["armed"]:
        _set_gate(False)


def _set_gate(on: bool) -> None:
    _htk["armed"] = on
    _htk["stack"].clear()
    try:
        if on:
            _htk_gate.enable()
        else:
            _htk_gate.disable()
    except Exception:  # noqa: BLE001
        _log_once("htk-hook", "Hard to Kill gate hook failed: " + traceback.format_exc().splitlines()[-1])
        return
    _log_once(f"htk-{on}", f"Hard to Kill: the DoT gate is {'on' if on else 'off'}")


def _is_status(cls) -> bool:
    try:
        return cls is not None and cls.Name == STATUS_SOURCE
    except Exception:  # noqa: BLE001
        return False


def _dot_now():
    """(is the damage behind this event a DoT tick, where that came from), or (None, why) when nothing says."""
    now = time.monotonic()
    ev = _htk["event"]
    if ev is not None:
        _htk["event"] = None                        # one event, one decision
        if now - ev[1] <= HTK_FRESH:
            return ev[0], "OnDamagedByEnemy"
    if _htk["stack"]:
        return _htk["stack"][-1], "inside TakeDamage"
    last = _htk["last"]
    if last is not None and now - last[1] <= HTK_FRESH:
        return last[0], "last TakeDamage"
    return None, "no damage seen"


@hook("WillowGame.WillowPlayerPawn:TakeDamage", Type.PRE, hook_identifier="wilhelm_htk_damage_pre")
def _htk_damage_pre(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if not _htk["armed"] or obj.Name != _htk["pawn"]:
        return
    try:
        dot = _is_status(args.DamageType)
    except Exception:  # noqa: BLE001
        dot = False
    _htk["stack"].append(dot)
    if len(_htk["stack"]) > 8:
        del _htk["stack"][:-8]
    _htk["last"] = (dot, time.monotonic())


@hook("WillowGame.WillowPlayerPawn:TakeDamage", Type.POST, hook_identifier="wilhelm_htk_damage_post")
def _htk_damage_post(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _htk["stack"] and obj.Name == _htk["pawn"]:
        _htk["stack"].pop()


@hook("WillowGame.SkillDefinition:OnDamagedByEnemy", Type.PRE, hook_identifier="wilhelm_htk_event")
def _htk_event(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Only recorded (never blocked): the event's own damage source, when the native call reaches Python."""
    if not _htk["armed"] or obj.Name != HTK_STACKS:
        return
    try:
        _htk["event"] = (_is_status(args.DamageSource), time.monotonic())
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.Behavior_CompareFloat:ApplyBehaviorToContext", Type.PRE, hook_identifier="wilhelm_htk_gate")
def _htk_gate(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    if obj.Name != HTK_ENTRY:
        return None
    try:
        bpd = obj.Outer
        skill = bpd.Outer if bpd is not None else None
        if skill is None or skill.Name != HTK_STACKS:
            return None
    except Exception:  # noqa: BLE001
        return None
    dot, how = _dot_now()
    _htk["how"][how] = _htk["how"].get(how, 0) + 1
    if not dot:
        _htk["passed"] += 1
        return None
    _htk["blocked"] += 1
    if _htk["blocked"] <= 3:
        _log(f"Hard to Kill: a damage-over-time tick added no stack (#{_htk['blocked']}, decided by {how})")
    return Block


def htk_status() -> str:
    return (f"Hard to Kill gate {'on' if _htk['armed'] else 'off'}: {_htk['passed']} stack events passed, "
            f"{_htk['blocked']} DoT ticks blocked; decided by {_htk['how'] or 'nothing yet'}")


HOOKS = [_htk_damage_pre, _htk_damage_post, _htk_event]
GATE_HOOKS = [_htk_gate]            # enabled by hard_to_kill_tick, never by the mod's enable
