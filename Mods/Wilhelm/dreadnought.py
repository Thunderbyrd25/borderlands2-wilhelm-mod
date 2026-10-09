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


_n = [0]


def _projectile(source, path: str, direction=None, offset=(0.0, 0.0, 0.0)) -> None:
    """One of his skill projectiles from `source` (the Jack mod's runtime Behavior_SpawnProjectile)."""
    pdef = _find("ProjectileDefinition", path)
    if pdef is None or source is None:
        _log_once("noproj:" + path, f"{path} not resident")
        return
    _n[0] += 1
    beh = unrealsdk.construct_object("Behavior_SpawnProjectile", source, f"WilhelmSkillShot_{_n[0]}", 0, None)
    beh.ProjectileDefinition = pdef
    beh.NumProjectiles = 1
    beh.RelativeLocation = unrealsdk.make_struct("Vector", X=offset[0], Y=offset[1], Z=offset[2])
    if direction is not None:
        beh.SpawnDirectionOverride = unrealsdk.make_struct("Vector", X=direction[0], Y=direction[1], Z=direction[2])
    beh.ApplyBehaviorToContext(ContextObject=source, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                               SelfObject=source, MyInstigatorObject=source, OtherEventParticipantObject=None,
                               EventData=unrealsdk.make_struct("BehaviorParameters"))


def _toward(a, b):
    d = (b.X - a.X, b.Y - a.Y, b.Z - a.Z)
    n = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) or 1.0
    return (d[0] / n, d[1] / n, d[2] / n)


# ---------------------------------------------------------------- events (from saint.py)
def on_cast(pc) -> None:
    """His action skill started (saint._started)."""
    now = time.monotonic()
    _state.update(cast=now, overcharge_done=_grade(pc, OVERCHARGE) <= 0, energize_next=None)


def on_saint(pc) -> None:
    """Saint appeared: Energize's clock starts (TPS: his IO graph, +0.5 s check, then a 6.0 s timer)."""
    if _grade(pc, ENERGIZE) > 0:
        _state["energize_next"] = time.monotonic() + ENERGIZE_FIRST


def on_end(pc) -> None:
    """His action skill ended (saint._ended): Zero Hour's zone at his feet."""
    _state.update(cast=None, energize_next=None, overcharge_done=True)
    if _grade(pc, ZERO_HOUR) <= 0 or pc.Pawn is None:
        return
    L = pc.Pawn.Location
    _state["zone"] = {"at": (L.X, L.Y, L.Z), "until": time.monotonic() + ZONE_SECONDS, "next": 0.0}
    try:
        from . import saint
        s = saint._current()
        if s is not None:
            _particle(s, ZERO_HOUR_BLAST)
            saint._play(s, ZERO_HOUR_SOUND)
        # the zone's look: TPS's own ZeroHour_HealingZone projectile at his feet (its TPS-only actor list is a stub:
        # the healing is ours, above)
        half = float(pc.Pawn.CylinderComponent.CollisionHeight) if pc.Pawn.CylinderComponent is not None else 44.0
        _projectile(pc.Pawn, ZONE_PROJECTILE, (0.0, 0.0, -1.0), (0.0, 0.0, -half))
    except Exception:  # noqa: BLE001
        _log_once("zone-fx", "Zero Hour visuals failed: " + traceback.format_exc().splitlines()[-1])
    _log_once("zone", f"Zero Hour zone for {ZONE_SECONDS:g} s at his feet")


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
        zone = _state["zone"]
        if zone is not None:
            if now >= zone["until"]:
                _state["zone"] = None
            elif now >= zone["next"]:
                zone["next"] = now + ZONE_EVERY
                _zone(pc, zone)
    except Exception:  # noqa: BLE001
        _log_once("fail", "driver failed: " + traceback.format_exc().splitlines()[-1])
