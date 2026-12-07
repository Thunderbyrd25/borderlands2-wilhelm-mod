"""
Cyber Commando (his middle tree) where TPS's data needs help in BL2 (docs: the Cyber Commando audit, 2026-10-09).

  Power Fist: BL2 runs the melee override natively (CanPerformMeleeSkill -> OnMeleeOverrideSkillActivated ->
    SpecialMove_PowerFist_Master, whose punch data the gate now copies). Two TPS-only parts are done here:
      - its cooldown: TPS's CharClass_Enforcer.MeleeSkillCooldownPoolDefinition is MeleeSkillCooldownPool_Enforcer
        (max = Att_PowerFist_Cooldown, 12 s; TPS Startup). His class is Gaige's copy, so it gets a pool of its own:
        BL2's MeleeSkillCooldownPool with a 12 s max;
      - his first-person arm: TPS hands Skel_Enforcer_Arms_PowerFist to WillowPlayerPawn.SetInstanceData as
        'HACK_ArmMesh', a TPS-only branch. His Arms mesh is set from the 1 s tick while the skill is learned.
    (The third-person arm is his BodyComposition switch PowerFistActive, flipped by the skill's own graph.)

  Augments on the menu's copy of his body: in the inventory BL2 draws a second copy of his body composition (depth
  group 2) built with every switch at its default, so it wore the plain arm / shoulder / legs while the world copy had
  the fist (`enforcer standin`, 2026-10-09). On every copy of his body the arm part wears the fist mesh (shoulder
  hidden) with Power Fist learned and the legs part the power legs with Shock Absorbers, from the 1 s tick.

  His voice (TPS: Wilhelm20_VoiceUpgrades, run from PlayerEvents_Enforcer on Oz skill events with Oz voice-filter
  nodes, none of which exist in BL2): Att_CyberCommando_ModLevel counts his learned augments (Power Fist, Shock
  Absorbers, Vengeance Cannon), and its switch posts a voice filter event on him, 0 -> VO_Mod_00, 1 -> 01, 2 -> 02,
  3 -> 04, with his "upgrade" line the first time each level is reached. Done here from the 1 s tick and on skill
  changes: posted when his pawn or the count changes, the line when the count goes up.

  Shock Absorbers: its bonus needs him firing while sprinting (TPS-native WillowPlayerPawn.AbleToFireWhileSprinting
    Skill). BL2's WillowPlayerPawn.CanSprint / CanContinueSprinting refuse a sprint while a weapon fires, so the bonus
    never met a shot. With the skill learned both answer as BL2's own checks would, minus "a weapon is firing" (zoom,
    crouch, melee, shared actions and injury still end it). His first-person hands tree (TPS's AnimTree_EnforcerHands)
    has two 'FireWhileSprintingSwitch' nodes, TPS's OzWillowAnimNode_OptimizeCondition retyped to AnimNodeBlend in the
    build: TPS's native picks their TRUE child while he fires on the run, BL2 leaves them on FALSE (the sprint pose:
    the gun stayed down, 2026-10-09). They are blended to TRUE while he fires sprinting and back when he stops.

  Vengeance Cannon: its trigger is native (shield broken after full -> VengeanceCannon_Active, 12 s; _Cooldown 30 s)
    and the shoulder cannon is his body switch; the shooting was a TPS weapon in TPS's extra weapon slot
    (Laser_VengenceCannon, an OzVengeanceCannonWeaponTypeDefinition: stubs in BL2). Fired here instead: while
    _Active runs and his gun fires, TPS's Projectile_VengeanceCannon every 0.7 s (the weapon's FireRate) toward his
    crosshair, its damage the weapon's: 3.2 x Init_WeaponDamage, status 0.3 x, incendiary (the projectile's own
    explosion and tracer, BL2 Startup's). Equip / unequip sounds at the skill's start and end.

  Augments on the menus' stand-in: the inventory / status screens draw a PlayerStandIn built from his body class, which
  the skill graphs never reach (the fist showed in play, not in the inventory, 2026-10-09). Its three switches are set
  from his grades when its body composition is built.
"""
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

SKILLS = "GD_Enforcer_Skills.CyberCommando."
POWER_FIST = SKILLS + "PowerFist"
COOLDOWN_TEMPLATE = ("ResourcePoolDefinition", "D_Resourcepools.PlayerPools.MeleeSkillCooldownPool")
COOLDOWN_NAME = "MeleeSkillCooldownPool_Wilhelm"
POWER_FIST_COOLDOWN = 12.0              # TPS: GD_Enforcer_Skills.Misc.Att_PowerFist_Cooldown
ARMS = "Char_Co_Enforcer.Mesh.Skel_Enforcer_Arms"
ARMS_FIST = "Char_Co_Enforcer.Mesh.Skel_Enforcer_Arms_PowerFist"
# augment skill -> his BodyComposition switch (BodyClass_Enforcer)
AUGMENTS = (("PowerFist", "PowerFistActive"), ("ShockAbsorbers", "ShockAbsorbersActive"),
            ("VengeanceCannon", "VengeanceCannonTrained"))
VOICE = "WilhelmCopy_Ake_Cork_VOBD.Cork_VOBD_PL_Enforcer.Ak_Play_VOBD_Cork_Enforcer_PL_VO_Mod_"
VOICE_BY_LEVEL = ("00", "01", "02", "04")
# His "upgrade" line, posted straight on his pawn (never through BL2's dialog system, see _say_upgrade)
UPGRADE_LINE = "WilhelmCopy_Ake_Cork_VOBD.Cork_VOBD_PL_Enforcer.Ak_Play_VOBD_Cork_Enforcer_PL_Upgrade"
_voice = {"pawn": None, "level": None, "upgrade_due": False}
_logged = set()


def _log_once(key: str, msg: str) -> None:
    if key not in _logged:
        _logged.add(key)
        character.diag("cybercommando: " + msg)


_last_logged: dict = {}


def _log_change(slot: str, msg: str) -> None:
    """Logged when `slot`'s message differs from its last one: the per-change lines (body copies, stand-ins, fire rate)
    used _log_once with the message in the key, a set that grew with every component name (2026-10-11 audit)."""
    if _last_logged.get(slot) != msg:
        _last_logged[slot] = msg
        character.diag("cybercommando: " + msg)


def _find(cls, path):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _grade(pc, path) -> int:
    d = _find("SkillDefinition", path)
    return int(pc.GetSkillGradeByDef(d)) if d is not None else 0


# ---------------------------------------------------------------- Dreadnought fixes (audit 2026-10-10)
# Termination Protocols: TPS's CharClass_Enforcer carries his injured-state override (EnforcerInjuredDefinitionOverride:
# walk, fire, shock aura, the nuke at bleed-out); his class is Gaige's copy, so FFYL stayed plain. Both of BL2's
# fields are set (which one the native reads is unconfirmed)
INJURED_OVERRIDE = ("InjuredDefinition", "GD_Enforcer_Streaming.Character.EnforcerInjuredDefinitionOverride")
# (Hard to Kill's DoT rule: BL2's SkillDamagedEventConstraintData has no NotOfDamageTypeConstraints, so the data fix
# that stood here threw every second; dreadnought.py gates the stack in Python instead, 2026-10-11)
# (Kinetic Armor's explosion is TPS's own now: the gate copies Explosion_Explosive_KineticShieldSkill, 2026-10-10)


def keep_injured_override(cd) -> None:
    over = _find(*INJURED_OVERRIDE)
    if cd is None or over is None:
        _log_once("tp-missing", f"{INJURED_OVERRIDE[1]} not resident yet: set once his package is loaded")
        return
    changed = []
    try:
        if cd.CharacterInjuredDefinitionOverride != over:
            cd.CharacterInjuredDefinitionOverride = over
            changed.append("CharacterInjuredDefinitionOverride")
    except Exception:  # noqa: BLE001
        pass
    try:
        if str(cd.InjuredDefOverridePath) != INJURED_OVERRIDE[1]:
            cd.InjuredDefOverridePath = INJURED_OVERRIDE[1]
            changed.append("InjuredDefOverridePath")
    except Exception:  # noqa: BLE001
        pass
    if changed:
        _log_once("tp-set", f"Termination Protocols: his class's injured override set ({', '.join(changed)})")


# Its sparks: the graph spawns PS_TerminationProtocol_Sparks on his 'SnapZoom' socket as FFYL starts (saved as
# ElecStorm) and Behavior_Destroy_11 removes it 1 s after OnDownStateEnd; players saw it stay on screen, flickering,
# until a save-quit (2026-11-01: an epilepsy risk). A net: 2 s out of FFYL, any of these sparks still on his mesh go.
TP_SPARKS = "PS_TerminationProtocol_Sparks"
TP_SPARKS_GRACE = 2.0
_tp = {"injured_at": 0.0}


def clear_tp_sparks(pawn) -> None:
    """From the 1 s tick."""
    if pawn is None:
        return
    now = time.monotonic()
    if bool(pawn.bIsInjured):
        _tp["injured_at"] = now
        return
    if now - _tp["injured_at"] < TP_SPARKS_GRACE:
        return
    mesh = pawn.Mesh
    if mesh is None:
        return
    for a in list(mesh.Attachments):
        c = a.Component
        try:
            t = c.Template if c is not None else None
        except Exception:  # noqa: BLE001  not a particle component
            continue
        if t is None or t.Name != TP_SPARKS or not c.bIsActive:
            continue
        c.DeactivateSystem()
        _log_once("tp-sparks", "Termination Protocols: its sparks were still on him after FFYL: switched off")


def keep_cooldown(cd) -> None:
    """His class's melee-skill cooldown pool: 12 s (Power Fist), made once under the class."""
    if cd is None:
        return
    pool = cd.MeleeSkillCooldownPoolDefinition
    if pool is not None and pool.Name == COOLDOWN_NAME:
        return
    try:
        pool = _find("ResourcePoolDefinition", f"{cd._path_name()}.{COOLDOWN_NAME}")
        if pool is None:
            template = _find(*COOLDOWN_TEMPLATE)
            pool = unrealsdk.construct_object("ResourcePoolDefinition", cd, COOLDOWN_NAME, 0, template)
        base = pool.BaseMaxValue
        base.BaseValueConstant = POWER_FIST_COOLDOWN
        base.BaseValueAttribute = None
        base.InitializationDefinition = None
        base.BaseValueScaleConstant = 1.0
        pool.BaseMaxValue = base
        cd.MeleeSkillCooldownPoolDefinition = pool
        _log_once("cooldown", f"Power Fist cooldown pool: {POWER_FIST_COOLDOWN:g} s")
    except Exception:  # noqa: BLE001
        _log_once("cooldown-fail", "Power Fist cooldown pool failed: " + traceback.format_exc().splitlines()[-1])


ARM_PARTS = ("Skel_EnforcerArm", "Skel_EnforcerPowerFist")
LEG_PARTS = ("Skel_EnforcerLegs", "Skel_EnforcerPowerLegs")
SHOULDER = "Skel_EnforcerShoulder"
MESHES = "Char_Co_Enforcer.Mesh."


OWNER_FLAGS = (("bOwnerNoSee", "SetOwnerNoSee"), ("bOnlyOwnerSee", "SetOnlyOwnerSee"))


def _match_owner_flags(body, c, name: str) -> list:
    """`c` sees / hides from its owner as its body copy does, through PrimitiveComponent's natives (they re-attach it,
    so the render proxy picks the flag up)."""
    changed = []
    for f, setter in OWNER_FLAGS:
        try:
            want = bool(getattr(body, f))
            if bool(getattr(c, f)) == want:
                continue
            try:
                getattr(c, setter)(want)
            except Exception:  # noqa: BLE001
                setattr(c, f, want)             # fallback: the property, then a hide / show so the proxy is rebuilt
                hidden = bool(c.HiddenGame)
                c.SetHidden(not hidden)
                c.SetHidden(hidden)
            changed.append(f"{body.Name} {name} {f}={want}")
        except Exception:  # noqa: BLE001
            pass
    return changed


def dress_body_copies(pawn, fist: bool, legs: bool) -> list:
    """Every copy of his body on the pawn: arm / legs parts' meshes and the shoulder's visibility to his grades."""
    changed = []
    for body in pawn.Components:
        try:
            if body is None or body.Class.Name != "SkeletalMeshComponent" or body.SkeletalMesh is None \
                    or body.SkeletalMesh.Name != BODY_MESH:
                continue
            for att in body.Attachments:
                c = att.Component
                if c is None or c.Class.Name != "SkeletalMeshComponent" or c.SkeletalMesh is None:
                    continue
                name = c.SkeletalMesh.Name
                want = None
                if name in ARM_PARTS:
                    want = ARM_PARTS[1] if fist else ARM_PARTS[0]
                elif name in LEG_PARTS:
                    want = LEG_PARTS[1] if legs else LEG_PARTS[0]
                elif name == SHOULDER and bool(c.HiddenGame) != fist:
                    c.SetHidden(fist)
                    changed.append(f"{body.Name} shoulder {'hidden' if fist else 'shown'}")
                if want is not None and want != name:
                    mesh = _find("SkeletalMesh", MESHES + want)
                    if mesh is not None:
                        c.SetSkeletalMesh(mesh)
                        changed.append(f"{body.Name} {name} -> {want}")
                # a part attached by a switch flip (learning / unlearning an augment, a respec, the skills' activation
                # after a spawn) misses its body's owner-no-see: BL2's player pawn has no ChangeInstanceDataSwitch of
                # its own (TPS's WillowPlayerPawn overrides it natively) and only SetOwnerVisibility, on view changes,
                # sets the parts' flags. Set through the natives, which re-attach the part: the property alone left
                # the render proxy as it was, the part stayed visible to him in first person (frozen, "floating"),
                # and every later SetOwnerNoSee saw nothing to change (2026-10-13). The body's shoulder cannon too:
                # TPS's owner never sees it (his first-person cannon is its own component, WilhelmCannon1P).
                if name in ARM_PARTS + LEG_PARTS + (SHOULDER, VC_CANNON_MESH):
                    changed += _match_owner_flags(body, c, name)
                    try:
                        if int(c.DepthPriorityGroup) != int(body.DepthPriorityGroup):
                            c.SetDepthPriorityGroup(int(body.DepthPriorityGroup))
                            changed.append(f"{body.Name} {name} depth group")
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001
            _log_once("copies-fail", "body copies failed: " + traceback.format_exc().splitlines()[-1])
    return changed


# The walk over every component and attachment of his pawn ran every second from the tick and 4 times a second from
# the menu camera (2026-10-11 audit): now only when its inputs change. Key: his pawn, the two grades, how many
# components the pawn has (the menu copy of his body comes and goes as a component) and how many parts are attached
# to his world body; and every DRESS_RECHECK s whatever the key says.
# After the key changes (a new pawn or map, a grade, a part count) every call re-dresses for DRESS_SETTLE s: the
# skills' own switch flips land after the grades change (a spawn, a respec), and a legs swap (one part for one) keeps
# every count of the key, so the floating legs waited up to DRESS_RECHECK s (2026-10-13). A switch flip on his pawn
# that reaches script (_switch_flipped) opens the window too.
DRESS_RECHECK = 10.0
DRESS_SETTLE = 15.0
_dress = {"key": None, "at": 0.0, "grades": None, "grades_at": 0.0, "settle": 0.0}


def _augment_grades(pc) -> tuple:
    """(Power Fist learned, Shock Absorbers learned), re-read at most once a second."""
    now = time.monotonic()
    if _dress["grades"] is None or now >= _dress["grades_at"]:
        _dress["grades"] = (_grade(pc, POWER_FIST) > 0, _grade(pc, SKILLS + "ShockAbsorbers") > 0)
        _dress["grades_at"] = now + 1.0
    return _dress["grades"]


def _dress_if_changed(pawn, pc, why: str) -> None:
    fist, legs = _augment_grades(pc)
    try:
        key = (pawn.Name, character.map_epoch(), fist, legs, len(pawn.Components),
               len(pawn.Mesh.Attachments) if pawn.Mesh is not None else 0)
    except Exception:  # noqa: BLE001
        key = None
    now = time.monotonic()
    if key is not None and key == _dress["key"] and now < _dress["at"] and now >= _dress["settle"]:
        return
    if key != _dress["key"]:
        _dress["settle"] = now + DRESS_SETTLE
    _dress["key"], _dress["at"] = key, now + DRESS_RECHECK
    changed = dress_body_copies(pawn, fist, legs)
    if changed:
        _log_change("copies", f"augments on his body copies ({why}): " + "; ".join(changed))


def augment_level(pc) -> int:
    return sum(1 for leaf, _sw in AUGMENTS if _grade(pc, SKILLS + leaf) > 0)


VOICE_REPOST_S = 3.0             # posted again this long after the first post on a pawn (its voice bank may load late)
# ...and then every this long while he is out: after a fast travel both early posts could land while the level was still
# loading, and his lines (challenge lines too) came out without the filter for the rest of the map (0.9.2 report,
# 2026-10-14). A post only sets the filter's RTPC on his pawn (no sound), so repeating it is free.
VOICE_KEEP_S = 5.0


def keep_voice(pc, why: str) -> None:
    """His voice filter for his augment count, posted when his pawn, the count or the map changes, again a few
    seconds after that, then every VOICE_KEEP_S and before each line of his (why "line"). Recorded as done only once posted with his voice bank in place: a session that
    installed him without a restart had it "done" before anything could play it (2026-10-12: a fully augmented save
    loaded without the cyborg voice; pawn names repeat across sessions, so it was never posted again)."""
    pawn = pc.Pawn
    if pawn is None:
        return
    level = augment_level(pc)
    path = pawn._path_name()
    from . import audio, character
    epoch = character.map_epoch()
    now = time.monotonic()
    key = (path, epoch)
    if _voice["pawn"] == key and _voice["level"] == level and why != "line":
        if now < (_voice.get("repost_at") or 0.0):
            return
        _voice["repost_at"] = now + VOICE_KEEP_S
    elif _voice["pawn"] != key or _voice["level"] != level:
        _voice["repost_at"] = now + VOICE_REPOST_S
    went_up = _voice["pawn"] == key and _voice["level"] is not None and level > _voice["level"]
    ev = _find("AkEvent", VOICE + VOICE_BY_LEVEL[min(level, 3)])
    if ev is None:
        _log_once("voice-missing", f"{VOICE}{VOICE_BY_LEVEL[min(level, 3)]} not resident: no voice upgrade yet")
        return
    if audio.bank_object("Voice") is None:
        _log_once("voice-nobank", "his voice bank is not loaded yet: the voice upgrade waits")
        return
    audio.bind_once("voice upgrade")
    pawn.PlayAkEvent(InSoundCue=ev, bNotReplicated=True)
    _voice.update(pawn=key, level=level)
    _log_once(f"voice:{level}:{epoch}", f"voice upgrade level {level} ({why})")
    if went_up:
        _voice["upgrade_due"] = True


def voice_line_started(talker) -> None:
    """voice.py: a line of his starts on his pawn: the filter is posted again first (cheap; see VOICE_KEEP_S)."""
    try:
        pc = talker.Controller if talker is not None else None
        if pc is not None and pc.Pawn == talker and character.is_wilhelm(pc):
            keep_voice(pc, "line")
    except Exception:  # noqa: BLE001
        pass


def _say_upgrade(pc) -> None:
    """His "upgrade" line after an augment is learned, from the 1 s tick once the game runs again.

    It used to be BL2's dialog event VOBD_PL_Upgrade (DialogPriority_90, the level of BL2's death lines and above the
    mission ECHO lines at 50) triggered on his DialogComponent from the skills screen's point-bought hook, i.e. inside
    the paused status menu. A tester who learned Power Fist mid-mission (Mercenary Day, 0.9.0) lost every NPC line for
    the rest of the mission (subtitles skipping forward with no audio) and every callout of his until a full restart
    (2026-10-12): BL2's dialog system stalled. The Wwise side was cleared offline (his VO_Mod events only set RTPC
    0x84b52065 on the posting object and stop a node no BL2 bank has; nothing of his touches player_callouts or a
    dialogue bus), so the line no longer goes through the dialog system at all: its AkEvent is posted on his pawn (the
    same voice bus, so Player Callouts still mutes it), and never while the game is paused."""
    if not _voice.get("upgrade_due"):
        return
    pawn = pc.Pawn
    if pawn is None:
        return
    try:
        if pc.IsPaused():
            return
    except Exception:  # noqa: BLE001
        pass
    _voice["upgrade_due"] = False
    ev = _find("AkEvent", UPGRADE_LINE)
    if ev is None:
        _log_once("upgrade-missing", f"{UPGRADE_LINE} not resident: no upgrade line")
        return
    pawn.PlayAkEvent(InSoundCue=ev, bNotReplicated=True)
    _log_change("upgrade", f"upgrade line posted on {pawn.Name}")


# Laser Sight (LezerFighter): TPS limits it to lasers with GD_PlayerShared.SkillConstraints.SkillConstraint_LaserOnly
# (a WeaponEquippedExpressionEvaluator on WT_Laser), TPS-only: its constraint loads as [None]. The user's rule
# (2026-10-09): with the lasers mod, lasers only (its weapon types' own WeaponType value); without it, every weapon,
# full strength. Its second constraint (on foot / riding in back) stays.
LASER_SIGHT = SKILLS + "LezerFighter"
LASER_WT = ("WeaponTypeDefinition", "GD_Cork_Weap_Lasers.A_Weapons.WT_Dahl_Laser")
_laser_sight = {"done": None}


# their card text follows what they do here (user, 2026-10-10)
LASER_TEXT = {
    "lasers": ("Increases [skill]Gun Damage[-skill] and [skill]Magazine Size[-skill] with all [skill]Laser "
               "Weapons[-skill].", ("Laser Damage: $NUMBER$", "Laser Magazine Size: $NUMBER$")),
    "all": ("Increases [skill]Gun Damage[-skill] and [skill]Magazine Size[-skill] with all weapons.",
            ("Gun Damage: $NUMBER$", "Magazine Size: $NUMBER$")),
}
DFA_TEXT = ("Your [skill]melee attacks[-skill] release an [skill]explosive nova[-skill] around you. Each rank "
            "increases its [skill]radius[-skill] and [skill]damage[-skill].",
            "Nova Radius and Damage: Rank $NUMBER$")


def _set_text(d, description: str, lines) -> None:
    if str(d.SkillDescription) != description:
        d.SkillDescription = description
    for pres, text in zip(list(d.SkillEffectPresentations), lines):
        if pres is not None and str(pres.Description) != text:
            pres.Description = text


def keep_texts(pc=None) -> None:
    d = _find("SkillDefinition", DEATH_FROM_ABOVE)
    if d is not None:
        _set_text(d, DFA_TEXT[0], (DFA_TEXT[1],))
    d = _find("SkillDefinition", LASER_SIGHT)
    if d is not None:
        mode = "lasers" if _find(*LASER_WT) is not None else "all"
        _set_text(d, *LASER_TEXT[mode])
        if _laser_magazine(d, mode) and pc is not None:
            _restart_tree_skill(pc, d)


# Laser Focus' magazine line (effect 2, card line 2). TPS: +2 rounds a rank, sized for laser magazines. Without the
# lasers mod it covers every gun, where a flat +2 means little to a 100-round Bandit drum: +4 % a rank instead (user,
# 2026-10-11; first 8 %, then 4 %).
LASER_MAG = {"lasers": ("MT_PostAdd", 2.0, 2.0, False), "all": ("MT_Scale", 0.0, 0.04, True)}


def _laser_magazine(d, mode: str) -> bool:
    """True when the effect was changed: a skill already running keeps the values it was activated with (0.9.2: the
    card said +20 % while the running skill still gave TPS's +2 rounds a rank, a 3-round gun at 15 with a +15 % class
    mod, 2026-10-14), so the caller restarts it."""
    kind, base, per, percent = LASER_MAG[mode]
    effects = list(d.SkillEffectDefinitions)
    if len(effects) < 3:
        return False
    e = effects[2]
    want = getattr(unrealsdk.find_enum("EModifierType"), kind)
    if e.ModifierType == want and abs(float(e.PerGradeUpgrade.BaseValueConstant) - per) < 1e-6:
        return False
    e.ModifierType = want
    b, p = e.BaseModifierValue, e.PerGradeUpgrade
    b.BaseValueConstant, b.BaseValueScaleConstant = base, 1.0
    p.BaseValueConstant, p.BaseValueScaleConstant = per, 1.0
    e.BaseModifierValue, e.PerGradeUpgrade = b, p
    effects[2] = e
    d.SkillEffectDefinitions = effects
    pres = list(d.SkillEffectPresentations)
    if len(pres) > 1 and pres[1] is not None:
        pres[1].bDisplayAsPercentage = percent
    _log_once("lasermag-" + mode, f"Laser Focus magazine: {'+4 % a rank' if percent else '+2 a rank'} ({mode})")
    return True


def _restart_tree_skill(pc, d) -> None:
    """Deactivate and re-activate a learned tree skill at its grade, so it runs with its definition's current values."""
    grade = int(pc.GetSkillGradeByDef(d))
    if grade <= 0:
        return
    manager = pc.GetSkillManager()
    try:
        manager.DeactivateSkill(SkillInstigator=pc, Definition=d)
    except Exception:  # noqa: BLE001
        pass
    manager.ActivateSkill(Definition=d, SkillInstigator=pc, SkillGrade=grade)
    _log_change("restart", f"{d.Name} restarted at grade {grade} with its new values")


def keep_laser_sight() -> None:
    d = _find("SkillDefinition", LASER_SIGHT)
    if d is None:
        return
    wt = _find(*LASER_WT)
    mode = "lasers" if wt is not None else "all"
    key = f"{d._path_name()}:{mode}"
    if _laser_sight["done"] == key:
        return
    cons = list(d.SkillConstraints)
    dead = [i for i, c in enumerate(cons)
            if c.Evaluator is None and (not list(c.EvaluatorDefinitions)
                                        or all(e is None for e in c.EvaluatorDefinitions))]
    ours = [i for i, c in enumerate(cons) if c.Evaluator is not None
            and c.Evaluator.Class.Name == "WeaponEquippedExpressionEvaluator"]
    if mode == "all":
        d.SkillConstraints = [c for i, c in enumerate(cons) if i not in dead and i not in ours]
        _log_once("lasersight-all", "Laser Sight: no lasers mod, every weapon")
    else:
        idx = (dead + ours)[0] if dead or ours else None
        ev = unrealsdk.construct_object("WeaponEquippedExpressionEvaluator", d, "WilhelmLaserOnly", 0, None)
        ev.WeaponType = wt.WeaponType
        if idx is None:
            _log_once("lasersight-noslot", "Laser Sight: no constraint slot to point at lasers")
            return
        c = cons[idx]
        c.Evaluator = ev
        c.EvaluatorDefinitions = []
        cons[idx] = c
        d.SkillConstraints = cons
        _log_once("lasersight-lasers", f"Laser Sight: lasers mod found, lasers only (WeaponType {int(wt.WeaponType)})")
    _laser_sight["done"] = key


def tick(pc) -> None:
    """From body's 1 s tick (Wilhelm only)."""
    try:
        # Termination Protocols' FFYL: set at registration only, before his package is loaded at every launch in the
        # players' logs ("not resident: stays plain FFYL", 2026-10-16/17): no aura, no nuke, and its screen effect
        # never cleared. Kept here until it is set (two field reads a second once it is)
        keep_injured_override(character.class_def())
        clear_tp_sparks(pc.Pawn)
        from . import voice
        voice.keep_suffocation_lines()
    except Exception:  # noqa: BLE001
        _log_once("tp-tick-fail", "Termination Protocols override failed: " + traceback.format_exc().splitlines()[-1])
    try:
        from . import dreadnought
        dreadnought.hard_to_kill_tick(pc)
        dreadnought.keep_kill_icons()
    except Exception:  # noqa: BLE001
        _log_once("htk-fail", "Hard to Kill gate failed: " + traceback.format_exc().splitlines()[-1])
    try:
        keep_laser_sight()
        keep_texts(pc)
    except Exception:  # noqa: BLE001
        _log_once("lasersight-fail", "Laser Sight setup failed: " + traceback.format_exc().splitlines()[-1])
    try:
        keep_voice(pc, "tick")
        _say_upgrade(pc)
    except Exception:  # noqa: BLE001
        _log_once("voice-fail", "voice upgrade failed: " + traceback.format_exc().splitlines()[-1])
    try:
        pawn = pc.Pawn
        if pawn is not None:
            _dress_if_changed(pawn, pc, "tick")
    except Exception:  # noqa: BLE001
        _log_once("copies-tick-fail", "body copies tick failed: " + traceback.format_exc().splitlines()[-1])
    try:
        pawn = pc.Pawn
        arms = getattr(pawn, "Arms", None) if pawn is not None else None
        if arms is None:
            return
        want = ARMS_FIST if _grade(pc, POWER_FIST) > 0 else ARMS
        cur = arms.SkeletalMesh
        if cur is not None and cur._path_name() == want:
            return
        if cur is not None and cur._path_name() not in (ARMS, ARMS_FIST):
            _log_once("arms-other", f"first-person arms are {cur._path_name()}: left alone")
            return
        mesh = _find("SkeletalMesh", want)
        if mesh is None:
            _log_once("arms-missing", f"{want} not resident")
            return
        arms.SetSkeletalMesh(mesh)
        _log_once("arms:" + want, f"first-person arms -> {want.rsplit('.', 1)[-1]}")
    except Exception:  # noqa: BLE001
        _log_once("tick-fail", "tick failed: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- the menus' stand-in
def _standin_grades(standin) -> dict:
    """{skill leaf: grade} for the character a stand-in shows: the local player's live tree, else its save."""
    out = {}
    try:
        pc = get_pc()
        pri = standin.OwningPRI
        # the live tree only while his pawn is in play: on the main menu the local controller has none (every grade
        # read 0 there, 2026-10-09); the save then
        if pc is not None and pc.Pawn is not None and character.is_wilhelm(pc) and pri is not None \
                and pc.PlayerReplicationInfo is not None and pri.Name == pc.PlayerReplicationInfo.Name:
            for leaf, _sw in AUGMENTS:
                out[leaf] = _grade(pc, SKILLS + leaf)
            return out
    except Exception:  # noqa: BLE001
        pass
    try:
        save = standin.SaveGame
        for entry in save.SkillData if save is not None else ():
            d = entry.SkillDefinition
            if d is not None and d.Name in dict(AUGMENTS):
                out[d.Name] = int(entry.Grade)
    except Exception:  # noqa: BLE001
        pass
    return out


BODY_MESH = "Skel_EnforcerBody"
AUGMENT_MESHES = ("Skel_EnforcerPowerFist", "Skel_EnforcerPowerLegs", "Skel_VengeanceCannon", "Skel_EnforcerArm",
                  "Skel_EnforcerShoulder", "Skel_EnforcerLegs")


def _standin_is_wilhelm(standin) -> bool:
    """By its body mesh: the main menu's stand-in has no PRI (the PRI check alone never matched, 2026-10-09)."""
    try:
        pri = standin.OwningPRI
        nid = pri.CharacterNameIdDef if pri is not None else None
        if nid is not None and nid.Name in (character.NAME_ID, character.BOOST_NAME_ID):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        mesh = standin.PlayerMeshComp.SkeletalMesh
        return mesh is not None and mesh.Name == BODY_MESH
    except Exception:  # noqa: BLE001
        return False


_RENDER_FLAGS = ("bOwnerNoSee", "bOnlyOwnerSee", "bInWorldForeground", "bAcceptsLights", "bAcceptsDynamicLights", "bAcceptsSkyLight",
                 "bUseOnePassLightingOnTranslucency", "bPlayerOwnerNoSee", "bOnlyPlayerOwnerSee",
                 "TranslucencySortPriority", "MotionBlurInstanceScale")


def _match_render(body, comp) -> None:
    """A part renders as the stand-in's body does (the Jack mod's wrist lasers on the status menu stand-in: a part
    without bInWorldForeground / the body's light environment and depth group draws as a faint ghost or not at all)."""
    try:
        if body.LightEnvironment is not None:
            comp.SetLightEnvironment(body.LightEnvironment)
    except Exception:  # noqa: BLE001
        pass
    try:
        comp.SetDepthPriorityGroup(int(body.DepthPriorityGroup))
    except Exception:  # noqa: BLE001
        pass
    for f in _RENDER_FLAGS:
        try:
            v = getattr(body, f)
            if getattr(comp, f) != v:
                setattr(comp, f, v)
        except Exception:  # noqa: BLE001
            pass
    try:
        comp.SetLightingChannels(body.LightingChannels)
    except Exception:  # noqa: BLE001
        pass


def _standin_parts(standin) -> list:
    out = []
    for comp in list(standin.Components) + [a.Component for a in standin.PlayerMeshComp.Attachments]:
        try:
            if comp is not None and comp.Class.Name == "SkeletalMeshComponent" and comp.SkeletalMesh is not None \
                    and comp.SkeletalMesh.Name in AUGMENT_MESHES and comp not in out:
                out.append(comp)
        except Exception:  # noqa: BLE001
            continue
    return out


MAIN_MENU_SWITCH = "IsInMainMenu"


def _at_main_menu(actor) -> bool:
    try:
        return str(actor.WorldInfo.GetMapName()).lower() == "menumap"
    except Exception:  # noqa: BLE001
        return False


def dress_standin(standin, why: str) -> None:
    from . import menudrones
    is_him = standin.PlayerMeshComp is not None and _standin_is_wilhelm(standin)
    menudrones.sync(standin, is_him and _at_main_menu(standin))
    if not is_him:
        return
    grades = _standin_grades(standin)
    done = []
    for leaf, switch in AUGMENTS:
        value = 1 if grades.get(leaf, 0) > 0 else 0
        try:
            standin.ChangeInstanceDataSwitch(SwitchName=switch, NewValue=value)     # PlayerStandIn's own signature
        except TypeError:
            standin.ChangeInstanceDataSwitch(Switch=switch, NewValue=value)
        done.append(f"{switch}={value}")
    # TPS's character select: his body class's 'IsInMainMenu' switch (1 shows the menu Wolf, SkeletalMeshComponent_173
    # at half scale beside him, and its four particle components; 0, the status / inventory screens, Saint's copy _174).
    # TPS's front end set it; BL2's never does (user 2026-11-01: "lets get wolf and saint at the main menu")
    menu = 1 if _at_main_menu(standin) else 0
    try:
        standin.ChangeInstanceDataSwitch(SwitchName=MAIN_MENU_SWITCH, NewValue=menu)
    except TypeError:
        standin.ChangeInstanceDataSwitch(Switch=MAIN_MENU_SWITCH, NewValue=menu)
    done.append(f"{MAIN_MENU_SWITCH}={menu}")
    # and the parts' meshes, as on the pawn's menu copy (if the switch does not re-attach them)
    done += dress_body_copies(standin, grades.get("PowerFist", 0) > 0, grades.get("ShockAbsorbers", 0) > 0)
    body = standin.PlayerMeshComp
    parts = _standin_parts(standin)
    for comp in parts:
        _match_render(body, comp)
        hidden = bool(comp.HiddenGame)
        comp.SetHidden(True)                    # render state picks the flags up
        comp.SetHidden(hidden)
    shown = [f"{c.SkeletalMesh.Name}{' (hidden)' if c.HiddenGame else ''}" for c in parts]
    _log_change("standin", f"stand-in augments ({why}): {', '.join(done)}; parts {shown}")


@hook("WillowGame.PlayerStandIn:PostInitBodyComposition", Type.POST, hook_identifier="wilhelm_standin_augments")
def _standin_built(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        try:
            mesh = obj.PlayerMeshComp.SkeletalMesh
            _log_once("standin-seen:" + str(mesh.Name if mesh else None),
                      f"stand-in {obj.Name} built: body {mesh.Name if mesh else None}, Wilhelm {_standin_is_wilhelm(obj)}")
        except Exception:  # noqa: BLE001
            _log_once("standin-seen-fail", "stand-in built, body unreadable: "
                      + traceback.format_exc().splitlines()[-1])
        dress_standin(obj, "body built")
    except Exception:  # noqa: BLE001
        _log_once("standin-fail", "stand-in augments failed: " + traceback.format_exc().splitlines()[-1])


def dress_all(why: str) -> str:
    """Console test (`enforcer standin`): every live stand-in, found by one scan."""
    out = []
    for si in unrealsdk.find_all("PlayerStandIn"):
        if si.Name.startswith("Default__"):
            continue
        try:
            mesh = si.PlayerMeshComp.SkeletalMesh if si.PlayerMeshComp is not None else None
            out.append(f"{si.Name} body {mesh.Name if mesh else None} Wilhelm {_standin_is_wilhelm(si)}")
            _last_logged.pop("standin", None)
            dress_standin(si, why)
            parts = _standin_parts(si) if si.PlayerMeshComp is not None else []
            out.append("  parts " + str([(c.SkeletalMesh.Name, bool(c.HiddenGame), int(c.DepthPriorityGroup),
                                           bool(c.bInWorldForeground)) for c in parts]))
            body = si.PlayerMeshComp
            out.append(f"  body dpg {int(body.DepthPriorityGroup)} foreground {bool(body.bInWorldForeground)}")
        except Exception:  # noqa: BLE001
            out.append(f"{si.Name}: " + traceback.format_exc().splitlines()[-1])
    try:
        others = [p for p in unrealsdk.find_all("WillowPlayerPawn") if not p.Name.startswith("Default__")]
        out.append("player pawns: " + str([(p.Name, p.Mesh.SkeletalMesh.Name if p.Mesh and p.Mesh.SkeletalMesh else None,
                                            p.Controller is not None) for p in others]))
        for p in others:
            if get_pc() is not None and p == get_pc().Pawn:
                continue
            for comp in p.Components:
                if comp is not None and comp.Class.Name == "SkeletalMeshComponent" and comp.SkeletalMesh is not None:
                    out.append(f"  {p.Name} {comp.Name} ({comp.SkeletalMesh.Name}) attachments "
                               + str([a.Component.SkeletalMesh.Name for a in comp.Attachments
                                      if a.Component is not None and getattr(a.Component, "SkeletalMesh", None)]))
    except Exception:  # noqa: BLE001
        out.append("player pawns: " + traceback.format_exc().splitlines()[-1])
    try:
        pawn = get_pc().Pawn
        body = pawn.Mesh
        out.append(f"your pawn {pawn.Name}: body dpg {int(body.DepthPriorityGroup)} foreground "
                   f"{bool(body.bInWorldForeground)} hidden {bool(body.HiddenGame)}")
        parts = []
        for comp in pawn.Components:
            try:
                if comp is not None and comp.Class.Name == "SkeletalMeshComponent" and comp.SkeletalMesh is not None:
                    parts.append((comp.SkeletalMesh.Name, bool(comp.HiddenGame), int(comp.DepthPriorityGroup),
                                  bool(comp.bInWorldForeground)))
            except Exception:  # noqa: BLE001
                continue
        out.append("  pawn parts " + str(parts))
        for comp in pawn.Components:
            try:
                if comp is None or comp.Class.Name != "SkeletalMeshComponent":
                    continue
                atts = []
                for att in comp.Attachments:
                    c = att.Component
                    if c is None:
                        continue
                    m = getattr(c, "SkeletalMesh", None) or getattr(c, "StaticMesh", None) or getattr(c, "Template", None)
                    atts.append((m.Name if m is not None else c.Class.Name, bool(c.HiddenGame), int(c.DepthPriorityGroup),
                                 bool(c.bInWorldForeground), str(att.BoneName)))
                out.append(f"  {comp.Name} ({comp.SkeletalMesh.Name}) attachments {atts}")
            except Exception:  # noqa: BLE001
                out.append(f"  {comp.Name}: " + traceback.format_exc().splitlines()[-1])
    except Exception:  # noqa: BLE001
        out.append("pawn: " + traceback.format_exc().splitlines()[-1])
    return "; ".join(out)


def _dress_pawn(pawn, why: str, force: bool = False) -> None:
    pc = pawn.Controller
    if pc is None or not character.is_wilhelm(pc):
        return
    if force:
        _dress["key"] = None
    _dress_if_changed(pawn, pc, why)


# the menu copy exists while the status menu shows him, and the player tick does not run there: dressed from the
# menu's own calls (its visibility, the status-menu switch, and the menu camera each frame, at most 4 times a second)
_menu_next = [0.0]


@hook("WillowGame.WillowPlayerPawn:SetMenuMeshVisibility", Type.POST, hook_identifier="wilhelm_menu_mesh_augments")
def _menu_mesh(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        _dress_pawn(obj, "menu mesh shown", force=True)
    except Exception:  # noqa: BLE001
        _log_once("menu-mesh-fail", "menu copy augments failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPlayerPawn:OnSetViewingStatusMenu", Type.POST, hook_identifier="wilhelm_menu_view_augments")
def _menu_view(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        _dress_pawn(obj, "status menu", force=True)
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.WillowPlayerPawn:CalcThirdPersonMenuCam", Type.POST, hook_identifier="wilhelm_menu_cam_augments")
def _menu_cam(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    now = time.monotonic()
    if now < _menu_next[0]:
        return
    _menu_next[0] = now + 0.25
    try:
        _dress_pawn(obj, "menu camera")
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.StatusMenuExGFxMovie:NotifySkillPointsChanged", Type.POST, hook_identifier="wilhelm_menu_skill_augments")
def _menu_skills(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """A point bought or a respec on the skills screen: the copies follow at once (the menu camera does not tick
    there)."""
    try:
        pc = get_pc()
        if pc is not None and pc.Pawn is not None:
            _dress["grades"] = None                 # a point bought: re-read the grades now
            _dress_pawn(pc.Pawn, "skills changed", force=True)
            if character.is_wilhelm(pc):
                keep_voice(pc, "skills changed")
    except Exception:  # noqa: BLE001
        _log_once("menu-skill-fail", "skills-screen augments failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPawn:ChangeInstanceDataSwitch", Type.POST, hook_identifier="wilhelm_switch_augments")
def _switch_flipped(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """A switch flip on the local player's pawn that reaches script (the console's, a stand-in's do not): the parts it
    attached are dressed on the next tick, and for DRESS_SETTLE s after (flips from the skills' native behaviours never
    reach Python; the key and the settle window cover those)."""
    try:
        pc = get_pc()
        if pc is not None and obj == pc.Pawn:
            _dress["key"] = None
            _dress["grades"] = None
    except Exception:  # noqa: BLE001
        pass


def parts_report(pawn) -> list:
    """Console probe (`enforcer parts`): every mesh component on his pawn and every attachment of each, with what
    decides whether he sees it. FIRST-PERSON LEAK marks a third-person part of his he would see in first person."""
    rows = []
    if pawn is None:
        return ["no pawn"]
    pc = pawn.Controller
    third = bool(getattr(pc, "bBehindView", False)) if pc is not None else False
    rows.append(f"pawn {pawn.Name} ({'third' if third else 'first'} person); body {getattr(pawn.Mesh, 'Name', None)}; "
                f"arms {getattr(getattr(pawn, 'Arms', None), 'Name', None)}")
    third_person_meshes = (BODY_MESH,) + AUGMENT_MESHES
    leaks = 0

    def mesh_of(c):
        for attr in ("SkeletalMesh", "StaticMesh", "Template"):
            m = getattr(c, attr, None) if hasattr(c, attr) else None
            if m is not None:
                return m.Name
        return None

    def row(c, parent: str) -> str:
        nonlocal leaks
        mesh = mesh_of(c)
        hidden, ons, oos = bool(c.HiddenGame), bool(c.bOwnerNoSee), bool(c.bOnlyOwnerSee)
        dpg = int(c.DepthPriorityGroup)
        leak = not third and mesh in third_person_meshes and not hidden and not ons
        leaks += leak
        return (f"{c.Name} [{c.Class.Name}] mesh {mesh} hidden {hidden} ownerNoSee {ons} onlyOwnerSee {oos} "
                f"dpg {dpg} parent {parent}" + ("  <- FIRST-PERSON LEAK" if leak else ""))

    seen = set()
    for comp in pawn.Components:
        try:
            if comp is None or not hasattr(comp, "HiddenGame") or "MeshComponent" not in comp.Class.Name:
                continue
            seen.add(comp.Name)
            rows.append(row(comp, "pawn"))
            for att in (comp.Attachments if hasattr(comp, "Attachments") else ()):
                c = att.Component
                if c is None or not hasattr(c, "HiddenGame"):
                    continue
                seen.add(c.Name)
                at = str(att.SocketName) if str(att.SocketName) != "None" else str(att.BoneName)
                rows.append("  " + row(c, f"{comp.Name}@{at}"))
        except Exception:  # noqa: BLE001
            rows.append(f"{getattr(comp, 'Name', '?')}: " + traceback.format_exc().splitlines()[-1])
    arms = getattr(pawn, "Arms", None)
    if arms is not None and arms.Name not in seen:
        try:
            rows.append(row(arms, "pawn.Arms"))
            for att in arms.Attachments:
                c = att.Component
                if c is not None and hasattr(c, "HiddenGame"):
                    rows.append("  " + row(c, f"{arms.Name}@{att.SocketName}"))
        except Exception:  # noqa: BLE001
            rows.append("arms: " + traceback.format_exc().splitlines()[-1])
    rows.append(f"{leaks} first-person leak(s)" if not third else "third person: leaks are checked in first person")
    return rows


@hook("WillowGame.StatusMenuExGFxMovie:extSkillActivate", Type.POST, hook_identifier="wilhelm_menu_skillact_augments")
def _menu_skill_act(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _menu_skills(obj, args, ret, func)


# PostInitBodyComposition is native and never reached Python (the main menu's stand-in was never dressed,
# 2026-10-09): its script calls are the triggers
@hook("WillowGame.PlayerStandIn:CustomizationApplied", Type.POST, hook_identifier="wilhelm_standin_custom_augments")
def _standin_customized(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        dress_standin(obj, "customization applied")
    except Exception:  # noqa: BLE001
        _log_once("standin-fail2", "stand-in augments failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.PlayerStandIn:Initialize", Type.POST, hook_identifier="wilhelm_standin_init_augments")
def _standin_init(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        dress_standin(obj, "initialize")
    except Exception:  # noqa: BLE001
        _log_once("standin-fail3", "stand-in augments failed: " + traceback.format_exc().splitlines()[-1])


SHOCK_ABSORBERS = SKILLS + "ShockAbsorbers"
_shock = {"by_pc": {}}


def _shock_on(pc) -> bool:
    """His Shock Absorbers grade, re-read at most once a second (these checks run every frame while he sprints); per
    controller name, so a co-op host's players don't evict each other, and no path built per call (2026-10-11 audit)."""
    now = time.monotonic()
    key = pc.Name
    got = _shock["by_pc"].get(key)
    if got is None or now >= got[0]:
        if len(_shock["by_pc"]) > 8:
            _shock["by_pc"].clear()
        got = (now + 1.0, character.is_wilhelm(pc) and _grade(pc, SHOCK_ABSORBERS) > 0)
        _shock["by_pc"][key] = got
    return got[1]


def _zoomed(weapon) -> bool:
    try:
        return weapon is not None and bool(weapon.bZoomed())
    except Exception:  # noqa: BLE001
        return False


@hook("WillowGame.WillowPlayerPawn:CanSprint", Type.PRE, hook_identifier="wilhelm_shock_cansprint")
def _can_sprint(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    pc = obj.Controller
    if pc is None or not _shock_on(pc):
        return None
    cls = pc.PlayerClass
    if cls is None or cls.SprintSettings is None or pc.bInSprintState or pc.bPerformingMeleeAttack \
            or _zoomed(obj.Weapon):
        return None                     # BL2's own answer (false for these)
    _log_once("shock-sprint", "Shock Absorbers: sprinting while firing allowed")
    return Block, True


@hook("WillowGame.WillowPlayerPawn:CanContinueSprinting", Type.PRE, hook_identifier="wilhelm_shock_keepsprint")
def _keep_sprint(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    pc = obj.Controller
    if pc is None or not _shock_on(pc):
        return None
    if int(pc.bDuck) != 0 or obj.bDeleteMe or obj.bIsDead or (obj.bIsInjured and not obj.bCanSprintWhileInjured) \
            or _zoomed(obj.Weapon) or pc.bPerformingSharedWeaponAction:
        return None
    try:                                        # held fire into a sprint: the hands follow the weapon, not the button
        _sprint_fire_update(pc, obj)
    except Exception:  # noqa: BLE001
        pass
    return Block, True


FIRE_SPRINT_NODE = "FireWhileSprintingSwitch"
# TPS's rule (its OzWillowAnimNode_OptimizeCondition, ANOCT_IsFiringMainWeaponAndSprinting, read from its exe
# 2026-10-14): while he sprints, the gun is up when the weapon is in its firing state (bIsFiringWeapon), the trigger is
# held (TPS-only bWantsToFire: our StartFire / StopFire hooks), the controller's bFireDelay is set or the pawn's
# FlashCount is above 0; up at once (BlendTime 0), down over the node's BlendOutTime, 1.5 s. 0.9.2.1 held it 0.6 s
# after the last IsFiring() and lowered it in 0.15 s: the gun dropped back to the sprint pose after a shot (report
# 2026-10-14).
FIRE_SPRINT_UP, FIRE_SPRINT_DOWN = 0.0, 1.5


def _firing_now(pc, pawn) -> bool:
    if _shock.get("trigger"):
        return True
    w = pawn.Weapon
    try:
        if w is not None and w.bIsFiringWeapon:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        if pc.bFireDelay:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        return int(pawn.FlashCount) > 0
    except Exception:  # noqa: BLE001
        return False


def _sprint_fire_update(pc, pawn) -> None:
    """Every sprint frame: TPS's condition, the hands raised or lowered when it changes."""
    want = _firing_now(pc, pawn)
    if want != _shock.get("raised"):
        _shock["raised"] = want
        _fire_sprint(pc, want)


def _fire_sprint_nodes(pawn) -> list:
    arms = getattr(pawn, "Arms", None)
    tree = arms.Animations if arms is not None else None
    if tree is None:
        return []
    nodes = []
    try:
        ret = tree.GetNodes(bForceRefresh=False)
        found = ret if isinstance(ret, (list, tuple)) else []
        nodes = [n for n in found if n is not None and str(n.NodeName) == FIRE_SPRINT_NODE]
    except Exception:  # noqa: BLE001
        nodes = []
    if not nodes:
        # two of them, one under each Posture node of the condition above (TPS's other OptimizeCondition): FindAnimNode
        # gives the first, the other is reached through its grandparent (only one was set: no change, 2026-10-09)
        first = arms.FindAnimNode(FIRE_SPRINT_NODE)
        if first is not None:
            nodes = [first]
            try:
                for posture in first.ParentNodes:
                    for top in posture.ParentNodes:
                        for child in top.Children:
                            node = child.Anim
                            for sub in (node.Children if node is not None and hasattr(node, "Children") else ()):
                                cand = sub.Anim
                                if cand is not None and str(cand.NodeName) == FIRE_SPRINT_NODE and cand not in nodes:
                                    nodes.append(cand)
            except Exception:  # noqa: BLE001
                _log_once("fs-walk-fail", "second FireWhileSprintingSwitch: " + traceback.format_exc().splitlines()[-1])
    return nodes


def _fire_sprint(pc, on: bool) -> int:
    pawn = pc.Pawn
    if pawn is None:
        return 0
    nodes = _fire_sprint_nodes(pawn)
    for n in nodes:
        n.SetBlendTarget(1.0 if on else 0.0, FIRE_SPRINT_UP if on else FIRE_SPRINT_DOWN)
    return len(nodes)


# ---------------------------------------------------------------- his posture and the sprint crosshair
# BL2's WillowWeapon::IsCrosshairEnabled (exe 0x11d5bd0) hides the crosshair while Pawn.bIsSprinting, called from C++
# (no hook sees it); its only script-side override, ActionSkill.OverrideCrosshairVisibility, is asked only while an
# action skill runs (WillowPawn.EnableActionSkill / ActionSkill.TearOff). TPS shows his crosshair for the whole sprint
# with Shock Absorbers (its IsCrosshairEnabled asks CanFireWhileSprintingSkill). So with the skill his bIsSprinting is
# held at 0 while he sprints. That value also picks BL2's AnimNodeBlendByPosture child (exe 0x701bb0), so the gate
# retypes his three posture nodes (hands x2, body) to plain AnimNodeBlendList and their child is picked here from the
# controller's bInSprintState: crouched 1, sprinting 2, else 0, as BL2's native does. Sprint speed is not
# bIsSprinting (SprintDefinition's FootSpeed x1.35); on a gamepad Pawn::MaxSpeedModifier scales a non-sprinting pawn by
# WalkingPct + (1 - WalkingPct) x stick, so WalkingPct is 1 while it is held at 0 (research report, 2026-10-14).
POSTURE_NAME = "Posture"
POSTURE_BLEND = 0.1                 # BL2's AnimNodeBlendByPosture switch time
POSTURE_RECHECK = 0.5               # the child is set again this often (a rebuilt tree starts on its saved child)
_posture = {"key": None, "nodes": [], "want": None, "at": 0.0, "zeroed": False, "walking_pct": None}


def _walk_tree(node, out: list, seen: set) -> None:
    """Every node under `node`, through each blend node's Children[].Anim (AnimTree.GetNodes gives Python nothing
    usable: the posture lookup found 0 nodes and he stayed on the saved Sprinting child, 2026-10-14)."""
    stack = [node]
    while stack:
        n = stack.pop()
        if n is None:
            continue
        try:
            path = n._path_name()
        except Exception:  # noqa: BLE001
            continue
        if path in seen:
            continue
        seen.add(path)
        try:
            if str(n.NodeName) == POSTURE_NAME and n.Class.Name == "AnimNodeBlendList":
                out.append(path)
        except Exception:  # noqa: BLE001
            pass
        try:
            children = n.Children
        except Exception:  # noqa: BLE001
            continue
        for c in children:
            try:
                stack.append(c.Anim)
            except Exception:  # noqa: BLE001
                continue


def _posture_nodes(pawn) -> list:
    """Paths of his retyped posture nodes (AnimNodeBlendList named Posture) on his first-person arms and his body;
    none before the gate's retype (BL2's own posture native still runs them, and nothing here touches bIsSprinting)."""
    out, seen = [], set()
    for comp in (getattr(pawn, "Arms", None), pawn.Mesh):
        tree = comp.Animations if comp is not None else None
        if tree is not None:
            _walk_tree(tree, out, seen)
    return out


def keep_posture(pc) -> None:
    """Every frame (Wilhelm): his posture child, and with Shock Absorbers bIsSprinting held at 0 while he sprints."""
    pawn = pc.Pawn
    if pawn is None:
        return
    arms = getattr(pawn, "Arms", None)
    key = (pawn.Name, character.map_epoch(),
           arms.SkeletalMesh.Name if arms is not None and arms.SkeletalMesh is not None else None,
           pawn.Mesh.SkeletalMesh.Name if pawn.Mesh is not None and pawn.Mesh.SkeletalMesh is not None else None)
    now = time.monotonic()
    if key != _posture["key"]:
        _posture.update(key=key, nodes=_posture_nodes(pawn), want=None)
        _log_change("posture", f"posture: {len(_posture['nodes'])} retyped posture node(s) driven from the sprint state")
    if not _posture["nodes"]:
        return
    sprint = bool(pc.bInSprintState)
    want = 1 if pawn.bIsCrouched else 2 if sprint else 0
    if want != _posture["want"] or now >= _posture["at"]:
        _posture["at"] = now + POSTURE_RECHECK
        first = want != _posture["want"]
        _posture["want"] = want
        for path in _posture["nodes"]:
            node = _find("AnimNodeBlendList", path)
            if node is not None and (first or int(node.ActiveChildIndex) != want):
                node.SetActiveChild(want, POSTURE_BLEND)
    if sprint and _shock_on(pc):
        if int(pawn.bIsSprinting) != 0:
            pawn.bIsSprinting = 0
        if not _posture["zeroed"]:
            _posture["zeroed"] = True
            _posture["walking_pct"] = float(pawn.WalkingPct)
            pawn.WalkingPct = 1.0
            _log_once("shock-crosshair", "Shock Absorbers: crosshair shown while sprinting (bIsSprinting held at 0)")
    elif _posture["zeroed"]:
        _posture["zeroed"] = False
        if _posture["walking_pct"] is not None:
            pawn.WalkingPct = _posture["walking_pct"]


@hook("WillowGame.WillowPlayerController:StartFire", Type.POST, hook_identifier="wilhelm_shock_raise")
def _fire_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if int(args.FireModeNum) == 0:
        _vc["held"] = True
    try:
        if int(args.FireModeNum) == 0 and _shock_on(obj):
            _shock["trigger"] = True                    # TPS's bWantsToFire: held, between semi-auto shots too
            if obj.bInSprintState and not _shock.get("raised"):
                _shock["raised"] = True
                n = _fire_sprint(obj, True)
                _log_once(f"shock-raise{n}", f"Shock Absorbers: firing on the run, {n} FireWhileSprintingSwitch node(s) -> TRUE")
    except Exception:  # noqa: BLE001
        _log_once("shock-raise-fail", "gun raise failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPlayerController:StopFire", Type.POST, hook_identifier="wilhelm_shock_lower")
def _fire_stopped(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if int(args.FireModeNum) == 0:
        _vc["held"] = False
        _shock["trigger"] = False                       # lowered by the sprint frames once nothing else fires


# ---------------------------------------------------------------- Vengeance Cannon
VC_ACTIVE = SKILLS + "VengeanceCannon_Active"
VC_PROJECTILE = "GD_Enforcer_Skills.Projectiles.Projectile_VengeanceCannon"
VC_INTERVAL = 0.7
VC_DAMAGE_SCALE, VC_STATUS_SCALE = 3.2, 0.3
VC_SOUND = "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_VengeanceCannon_"
VC_FIRE_SOUND = "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_Vengeance_Fire"
VC_AIM = 6000.0
_vc = {"check": 0.0, "active": False, "next": 0.0, "capture": None, "damage": (0.0, 0.0), "comp": None,
       "idle_at": 0.0, "hide_at": 0.0, "fx1p": {}}
VC_FLASH_RESET = 1.5    # s after a first-person flash: its pool emitter gets the pool's render flags back, done or not
# His cannon as TPS shows it (TPS's own code, read from its exe 2026-10-10: OzWillowVengeanceCannonWeapon adds only
# PlayFireEffects; the rest is WillowWeapon script; its AimIK / limits / aim speed are never used: no aiming):
#   first person: the weapon's gestalt mesh on the arms' AdditionalMainWeapon socket, no offset, owner-only,
#     bInWorldForeground, no shadow, the arms' light environment, no FOV of its own (the foreground FOV is the main
#     gun's); it plays the first-person set (Equip unfolds by its Root keys, Fire moves the turret bones);
#   third person: the body's 'VengeanceCannon' part (owner never sees it): equip = EquippedSwitch 1 (Idle) then
#     CustomAnimSlot 'VengeanceCannon_Equip'; fire = slot 'VengeanceCannon_Fire'; put-down = switch 0, slot UnEquip;
#   shots: from the weapon's 'Muzzle' (gestalt: Vengeance_Barrel_Muzzle) along his aim.
# Both meshes run AnimTree_VengeanceCannon3rdP (EquippedSwitch over Equip / Idle, under a slot whose default name is
# CustomAnimSlot), the first-person one with the first-person set (same sequence names). A hand-built
# AnimNodeSequence crashed the engine (2026-10-09): only a tree asset is instanced.
VC_MESH = "WilhelmCopy_Weap_Co_Vengeance.GestaltDef_VengeanceCannon_GestaltSkeletalMesh"
VC_ANIMSET = "Anim_Co_1st_Person.1st_Person_Enforcer_VengeanceCannon"
VC_TREE = "GD_Enforcer_Streaming.AnimTree_VengeanceCannon3rdP"
VC_SOCKET = "AdditionalMainWeapon"
VC_MUZZLE = "Vengeance_Barrel_Muzzle"
VC_CANNON_MESH = "Skel_VengeanceCannon"
VC_BODY_MUZZLE = "Muzzle"
# its muzzle flash: none in the cannon's own data (TPS's laser weapon defaults); BL2's E-tech incendiary flash, the
# family of the tracer its shot already draws (Startup)
VC_FLASH = "WilhelmCopy_FX_CO_Wep_Laser.Particles.Muzzle.Part_Laser_Muzzle_Incendiary"
VC_FLASH_AHEAD, VC_FLASH_SCALE, VC_FLASH_SCALE_1P = 40.0, 1.0, 1.0      # TPS's own flash at its own size
# its muzzle light, TPS's own (WT_Vengeance_Cannon.MuzzleFlashLightTemplate = WillowPointLight_16): radius 1024,
# falloff 10, brightness 1 -> 0 and colour (255,224,192) -> (255,160,128) over 0.1 s. Its TimeShift keys are a
# TPS-only property (the lasers mod's finding), so the fade is run here, on a point light at the cannon's muzzle
VC_LIGHT_RADIUS, VC_LIGHT_FALLOFF, VC_LIGHT_TIME = 1024.0, 10.0, 0.1
VC_LIGHT_FROM, VC_LIGHT_TO = (255, 224, 192), (255, 160, 128)


def _vc_cannon(pawn):
    """His body's shoulder cannon (third person), on the world copy of his body."""
    best = None
    for body in pawn.Components:
        try:
            if body is None or body.Class.Name != "SkeletalMeshComponent" or body.SkeletalMesh is None \
                    or body.SkeletalMesh.Name != BODY_MESH:
                continue
            for att in body.Attachments:
                c = att.Component
                if c is not None and getattr(c, "SkeletalMesh", None) is not None \
                        and c.SkeletalMesh.Name == VC_CANNON_MESH:
                    if best is None or int(body.DepthPriorityGroup) == int(pawn.Mesh.DepthPriorityGroup):
                        best = c
        except Exception:  # noqa: BLE001
            continue
    return best


def _vc_first_person(pawn, make: bool):
    comp = _find("SkeletalMeshComponent", _vc["comp"]) if _vc["comp"] else None
    if comp is not None or not make:
        return comp
    arms = getattr(pawn, "Arms", None)
    mesh, aset, tree = _find("SkeletalMesh", VC_MESH), _find("AnimSet", VC_ANIMSET), _find("WillowAnimTree", VC_TREE)
    if arms is None or mesh is None or aset is None or tree is None:
        _log_once("vc-1p-missing", f"first-person cannon parts not resident ({VC_MESH}, {VC_ANIMSET}, {VC_TREE})")
        return None
    comp = unrealsdk.construct_object("SkeletalMeshComponent", pawn, "WilhelmCannon1P", 0, None)
    comp.SetSkeletalMesh(mesh)
    comp.AnimSets = [aset]
    comp.SetAnimTreeTemplate(tree)
    comp.bOnlyOwnerSee = True
    comp.bInWorldForeground = True
    comp.CastShadow = False
    comp.bCastDynamicShadow = False
    try:
        if arms.LightEnvironment is not None:
            comp.SetLightEnvironment(arms.LightEnvironment)
        comp.SetDepthPriorityGroup(int(arms.DepthPriorityGroup))
    except Exception:  # noqa: BLE001
        pass
    arms.AttachComponentToSocket(comp, VC_SOCKET)
    _vc["comp"] = comp._path_name()
    return comp


def _vc_tree_play(comp, anim: str, switch=None) -> float:
    """TPS's calls on a cannon mesh: EquippedSwitch to `switch` (instant), then `anim` on CustomAnimSlot. The equip
    plays on the switch's own Equip sequence (the slot call alone showed nothing, 2026-10-10), then Idle after it."""
    if comp is None or comp.Animations is None:
        return 0.0
    if anim == "VengeanceCannon_Equip":
        sw = comp.FindAnimNode("EquippedSwitch")
        if sw is not None:
            sw.SetBlendTarget(0.0, 0.0)
            seq = sw.Children[0].Anim
            if seq is not None:
                seq.PlayAnim(bLoop=False, InRate=1.0, StartTime=0.0)
                length = float(seq.AnimSeq.SequenceLength) if seq.AnimSeq is not None else 0.0
                _vc["idle_at"] = time.monotonic() + max(0.05, length)
                return length
    if switch is not None:
        sw = comp.FindAnimNode("EquippedSwitch")
        if sw is not None:
            sw.SetBlendTarget(float(switch), 0.0)
            if switch == 1:
                idle = sw.Children[1].Anim
                if idle is not None:
                    idle.PlayAnim(bLoop=True, InRate=1.0, StartTime=0.0)
    slot = comp.FindAnimNode("CustomAnimSlot")
    if slot is None:
        tree = comp.Animations
        slot = tree.Children[0].Anim if len(tree.Children) else None
    if slot is None:
        return 0.0
    r = slot.PlayCustomAnim(AnimName=anim, Rate=1.0, BlendInTime=0.05, BlendOutTime=0.05, bLooping=False,
                            bOverride=True)
    return float(r[0] if isinstance(r, tuple) else r or 0.0)


def _vc_fold(comp) -> bool:
    """The folded pose TPS puts down to: EquippedSwitch 0 on the Equip sequence held at its first frame (ours had
    played it through to make the equip show, so it stayed unfolded, 2026-10-10)."""
    try:
        sw = comp.FindAnimNode("EquippedSwitch") if comp is not None and comp.Animations is not None else None
        if sw is None:
            return False
        sw.SetBlendTarget(0.0, 0.0)
        seq = sw.Children[0].Anim
        if seq is not None:
            seq.StopAnim()
            seq.SetPosition(0.0, False)
        return True
    except Exception:  # noqa: BLE001
        _log_once("vc-fold-fail", "cannon fold failed: " + traceback.format_exc().splitlines()[-1])
        return False


def _vc_idle(pawn) -> None:
    """After the equip: EquippedSwitch to Idle (looping) on both cannons."""
    for comp in (_vc_first_person(pawn, False), _vc_cannon(pawn)):
        try:
            sw = comp.FindAnimNode("EquippedSwitch") if comp is not None and comp.Animations is not None else None
            if sw is not None:
                sw.SetBlendTarget(1.0, 0.1)
                idle = sw.Children[1].Anim
                if idle is not None:
                    idle.PlayAnim(bLoop=True, InRate=1.0, StartTime=0.0)
        except Exception:  # noqa: BLE001
            continue


def _vc_light(pawn, third: bool = False):
    """The muzzle light of the cannon fired from: the first-person cannon's, or in third person the body cannon's
    (one each, made once)."""
    key = "light3" if third else "light"
    light = _find("PointLightComponent", _vc[key]) if _vc.get(key) else None
    if light is not None:
        return light
    host, sock = (_vc_cannon(pawn), VC_BODY_MUZZLE) if third else (_vc_first_person(pawn, False), VC_MUZZLE)
    if host is None:
        return None
    light = unrealsdk.construct_object("PointLightComponent", pawn, "WilhelmCannonLight3P" if third
                                       else "WilhelmCannonLight", 0, None)
    light.Radius = VC_LIGHT_RADIUS
    light.FalloffExponent = VC_LIGHT_FALLOFF
    light.CastShadows = False
    light.Brightness = 0.0
    host.AttachComponentToSocket(light, sock)
    _vc[key] = light._path_name()
    return light


def _vc_light_set(light, k: float) -> None:
    """k = 0 at the shot, 1 when it is out."""
    k = max(0.0, min(1.0, k))
    c = tuple(int(VC_LIGHT_FROM[i] + (VC_LIGHT_TO[i] - VC_LIGHT_FROM[i]) * k) for i in range(3))
    color = unrealsdk.make_struct("Color", R=c[0], G=c[1], B=c[2], A=0)
    try:
        light.SetLightProperties(NewBrightness=1.0 - k, NewLightColor=color, NewLightFunction=None)
    except Exception:  # noqa: BLE001
        light.Brightness = 1.0 - k
        light.LightColor = color


def _vc_light_tick(pawn) -> None:
    at = _vc.get("light_at")
    if not at:
        return
    key = _vc.get("light_key", "light")
    light = _find("PointLightComponent", _vc[key]) if _vc.get(key) else None
    if light is None:
        _vc["light_at"] = 0.0
        return
    k = (time.monotonic() - at) / VC_LIGHT_TIME
    _vc_light_set(light, k)
    if k >= 1.0:
        _vc["light_at"] = 0.0


def _vc_flash(pawn, at=None, direction=None) -> None:
    """The muzzle flash at the muzzle's world point, along the shot (attached to the socket it never showed,
    2026-10-10)."""
    import math
    ps = _find("ParticleSystem", VC_FLASH)
    if ps is None:
        _log_once("vc-noflash", f"{VC_FLASH} not resident: no muzzle flash")
        return
    if at is None:
        return
    d = direction or (1.0, 0.0, 0.0)
    pitch = int(math.atan2(d[2], math.hypot(d[0], d[1])) * 32768 / math.pi)
    yaw = int(math.atan2(d[1], d[0]) * 32768 / math.pi)
    # first person (TPS: the flash rides the first-person weapon mesh): attached to the cannon's muzzle and drawn as it
    # is, foreground and owner-only; flags set before it is re-registered (set after spawning, they never applied:
    # nothing showed in first person, 2026-10-10)
    third = _vc_third(pawn)
    try:
        light = _vc_light(pawn, third)
        if light is not None:
            _vc_light_set(light, 0.0)
            _vc["light_at"] = time.monotonic()
            _vc["light_key"] = "light3" if third else "light"
            _log_once("vc-light", "muzzle light on (TPS's WillowPointLight_16 values)")
    except Exception:  # noqa: BLE001
        _log_once("vc-light-fail", "muzzle light failed: " + traceback.format_exc().splitlines()[-1])
    fp = _vc_first_person(pawn, False)
    if fp is not None and not third:
        try:
            ffx = pawn.WorldInfo.MyEmitterPool.SpawnEmitterMeshAttachment(
                EmitterTemplate=ps, Mesh=fp, AttachPointName=VC_MUZZLE, bAttachToSocket=True)
            if ffx is not None:
                ffx.bOnlyOwnerSee = True
                ffx.bInWorldForeground = True
                ffx.SetDepthPriorityGroup(int(fp.DepthPriorityGroup))
                ffx.SetScale(VC_FLASH_SCALE_1P)                 # fainter than TPS's at 1 (2026-10-10)
                ffx.SetHidden(True)
                ffx.SetHidden(False)
                ffx.ActivateSystem(True)
                # a pool emitter: the pool hands it out again with these flags (Saint's and Wolf's jets drew with
                # them and showed to no one, 2026-10-12); _vc_flash_cleanup puts the pool's own back
                _vc["fx1p"][ffx._path_name()] = time.monotonic()
                _log_once("vc-flash-1p", f"first-person muzzle flash: {ffx.Name} on {VC_MUZZLE}")
        except Exception:  # noqa: BLE001
            _log_once("vc-flash-1p-fail", "first-person muzzle flash failed: "
                      + traceback.format_exc().splitlines()[-1])
    if not third:
        return
    # third person (TPS's AttachThirdPersonMuzzleFlash): on the body cannon's Muzzle socket, following it
    body = _vc_cannon(pawn)
    if body is not None:
        try:
            tfx = pawn.WorldInfo.MyEmitterPool.SpawnEmitterMeshAttachment(
                EmitterTemplate=ps, Mesh=body, AttachPointName=VC_BODY_MUZZLE, bAttachToSocket=True)
            if tfx is not None:
                tfx.SetScale(VC_FLASH_SCALE)
                _log_once("vc-flash-3p", f"third-person muzzle flash: {tfx.Name} on {VC_BODY_MUZZLE}")
                return
        except Exception:  # noqa: BLE001
            _log_once("vc-flash-3p-fail", "third-person muzzle flash failed: "
                      + traceback.format_exc().splitlines()[-1])
    # fallback: the world flash at the muzzle point
    try:
        fx = pawn.WorldInfo.MyEmitterPool.SpawnEmitter(
            EmitterTemplate=ps, SpawnLocation=unrealsdk.make_struct("Vector", X=at[0], Y=at[1], Z=at[2]),
            SpawnRotation=unrealsdk.make_struct("Rotator", Pitch=pitch, Yaw=yaw, Roll=0))
        if fx is not None:
            fx.SetScale(VC_FLASH_SCALE)
        cam = pawn.Location
        dist = math.sqrt((at[0] - cam.X) ** 2 + (at[1] - cam.Y) ** 2 + (at[2] - cam.Z) ** 2)
        _log_once("vc-flash", f"muzzle flash: {fx.Name if fx is not None else None}, {dist:.0f} u from his origin")
    except Exception:  # noqa: BLE001
        _log_once("vc-flash-fail", "muzzle flash failed: " + traceback.format_exc().splitlines()[-1])


def _vc_show(pawn, on: bool) -> None:
    if pawn is None:
        return
    body = _vc_cannon(pawn)
    if on:
        fp = _vc_first_person(pawn, True)
        if fp is not None:
            fp.SetHidden(False)
        length = _vc_tree_play(fp, "VengeanceCannon_Equip", switch=1)
        _vc_tree_play(body, "VengeanceCannon_Equip", switch=1)
        _log_once("vc-1p", f"cannon equipped (first person {length:.2f} s, body cannon {body is not None})")
    else:
        fp = _vc_first_person(pawn, False)
        length = _vc_tree_play(fp, "VengeanceCannon_UnEquip", switch=0)
        _vc_tree_play(body, "VengeanceCannon_UnEquip", switch=0)
        _vc["hide_at"] = time.monotonic() + max(0.1, length)


def _vc_slot_play(pawn, anim: str, loop: bool) -> float:
    """Fire on both cannon meshes."""
    length = _vc_tree_play(_vc_first_person(pawn, False), anim)
    _vc_tree_play(_vc_cannon(pawn), anim)
    return length


def _vc_view_point(pc, m):
    """A first-person (foreground FOV) point to the world point drawn at the same screen spot and depth: TPS's
    GetPhysicalFireStartLoc passes the muzzle through the controller for this (the trail left the barrel there; ours
    started off the bottom of the view, 2026-10-10). Camera space: depth kept, sideways / up scaled by
    tan(world FOV / 2) / tan(foreground FOV / 2)."""
    import math
    try:
        r = pc.GetPlayerViewPoint(out_Location=unrealsdk.make_struct("Vector"),
                                  out_rotation=unrealsdk.make_struct("Rotator"))
        cam, rot = r[0], r[1]
    except Exception:  # noqa: BLE001
        try:
            r = pc.GetPlayerViewPoint(unrealsdk.make_struct("Vector"), unrealsdk.make_struct("Rotator"))
            cam, rot = r[0], r[1]
        except Exception:  # noqa: BLE001
            _log_once("vc-view-fail", "view point unreadable: " + traceback.format_exc().splitlines()[-1])
            return m
    # the call's tuple order differs from the parameter order: picked by type (a Vector read as the rotation stopped
    # every shot, 2026-10-10)
    parts = r if isinstance(r, tuple) else (r,)
    cam = next((x for x in parts if hasattr(x, "X") and hasattr(x, "Z")), None)
    rot = next((x for x in parts if hasattr(x, "Pitch")), None)
    if cam is None or rot is None:
        _log_once("vc-view-parts", f"view point parts unreadable: {[type(x).__name__ for x in parts]}")
        return m
    try:
        world = float(pc.GetFOVAngle())
        fore = float(pc.GetFOVAngleForeground())
    except Exception:  # noqa: BLE001
        return m
    if world <= 0 or fore <= 0:
        return m
    k = math.tan(math.radians(world) / 2) / math.tan(math.radians(fore) / 2)
    pitch, yaw, roll = (rot.Pitch * math.pi / 32768.0, rot.Yaw * math.pi / 32768.0, rot.Roll * math.pi / 32768.0)
    cp, sp, cy, sy = math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
    fwd = (cp * cy, cp * sy, sp)
    right = (-sy, cy, 0.0)
    up = (-sp * cy, -sp * sy, cp)
    d = (m[0] - cam.X, m[1] - cam.Y, m[2] - cam.Z)
    x = sum(d[i] * fwd[i] for i in range(3))
    y = sum(d[i] * right[i] for i in range(3)) * k
    z = sum(d[i] * up[i] for i in range(3)) * k
    _log_once("vc-fov", f"first-person muzzle: FOV {world:.0f} / foreground {fore:.0f}, lateral x{k:.2f}")
    c = (cam.X, cam.Y, cam.Z)
    return tuple(c[i] + fwd[i] * x + right[i] * y + up[i] * z for i in range(3))


def _vc_third(pawn) -> bool:
    return bool(getattr(pawn.Controller, "bBehindView", False)) if pawn is not None else False


def _vc_muzzle(pawn, third: bool = False):
    """World location of the cannon's muzzle: the first-person cannon's, or in third person the body cannon's
    'Muzzle' (bone Barrel; TPS's third-person flash and shot start there)."""
    comp, sock = (_vc_cannon(pawn), VC_BODY_MUZZLE) if third else (_vc_first_person(pawn, False), VC_MUZZLE)
    if comp is None:
        return None
    try:
        r = comp.GetSocketWorldLocationAndRotation(InSocketName=sock,
                                                   OutLocation=unrealsdk.make_struct("Vector"),
                                                   OutRotation=unrealsdk.make_struct("Rotator"))
        if isinstance(r, tuple) and r[0]:
            return r[1]
    except Exception:  # noqa: BLE001
        _log_once("vc-muzzle-fail", "cannon muzzle unreadable: " + traceback.format_exc().splitlines()[-1])
    return None


def _vc_active(pc) -> bool:
    now = time.monotonic()
    if now >= _vc["check"]:
        _vc["check"] = now + 0.25
        was = _vc["active"]
        d = _find("SkillDefinition", VC_ACTIVE)
        try:
            _vc["active"] = d is not None and \
                pc.GetSkillManager().GetActiveSkillForInstigatorByDefinition(pc, d) is not None
        except Exception:  # noqa: BLE001
            _vc["active"] = False
        if _vc["active"] != was:
            _vc_sound(pc.Pawn, "Equip" if _vc["active"] else "Unequip")
            try:
                _vc_show(pc.Pawn, _vc["active"])
            except Exception:  # noqa: BLE001
                _log_once("vc-1p-fail", "first-person cannon failed: " + traceback.format_exc().splitlines()[-1])
            if _vc["active"]:
                _vc["damage"] = _vc_damage(pc)
                _log_once("vc-on", f"Vengeance Cannon active: {_vc['damage'][0]:.0f} damage a shot")
    return _vc["active"]


def _vc_sound(pawn, which: str) -> None:
    ev = _find("AkEvent", VC_SOUND + which)
    if ev is not None and pawn is not None:
        try:
            pawn.PlayAkEvent(InSoundCue=ev, bNotReplicated=True)
        except Exception:  # noqa: BLE001
            pass


def _vc_damage(pc):
    """(shot, status) damage: Init_WeaponDamage x 3.2 / x 0.3 for a weapon of his effective level. TPS spawns the
    cannon at his GetGameStage (SpawnAndGiveScriptedWeapon), his level + OP at the cap; this read the HELD gun's
    level before 0.9.2 (oplevel.py)."""
    from . import oplevel
    pawn = pc.Pawn
    if pawn is None:
        return (0.0, 0.0)
    level = oplevel.pet_level(pawn)
    return tuple(oplevel.weapon_damage(pawn, level, scale) for scale in (VC_DAMAGE_SCALE, VC_STATUS_SCALE))


def _vc_dress(proj) -> None:
    dmg, status = _vc["damage"]
    try:
        proj.Damage = dmg
        proj.StatusEffectDamage = status
        proj.StatusEffectChanceModifier = 1.0
    except Exception:  # noqa: BLE001
        _log_once("vc-dress-fail", "cannon shot damage failed: " + traceback.format_exc().splitlines()[-1])


FIRE_INTERVAL = ("AttributeDefinition", "D_Attributes.Weapon.WeaponFireInterval")


def _vc_rate_scale(pc) -> float:
    """His fire-rate bonuses on the cannon: TPS's cannon is a weapon, so they speed it up (it felt faster there,
    2026-10-10). The equipped gun's modified fire interval over its base value, clamped to 0.25..1.5."""
    try:
        attr = _find(*FIRE_INTERVAL)
        w = pc.Pawn.Weapon
        if attr is None or w is None:
            return 1.0
        cur = attr.GetValue(w)
        cur = float(cur[0] if isinstance(cur, tuple) else cur)
        base = attr.GetBaseValue(w)
        base = float(base[0] if isinstance(base, tuple) else base)
        if cur <= 0 or base <= 0:
            return 1.0
        scale = max(0.25, min(1.5, cur / base))
        _log_change("vc-rate", f"cannon fire interval x{scale:.2f} (his fire-rate bonuses)")
        return scale
    except Exception:  # noqa: BLE001
        _log_once("vc-rate-fail", "fire-rate read failed: " + traceback.format_exc().splitlines()[-1])
        return 1.0


def _vc_fire(pc) -> None:
    import math
    from . import dreadnought
    pawn = pc.Pawn
    r = pc.Rotation
    pitch, yaw = r.Pitch * math.pi / 32768.0, r.Yaw * math.pi / 32768.0
    view = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
    L = pawn.Location
    eye = float(pawn.BaseEyeHeight) if hasattr(pawn, "BaseEyeHeight") else 60.0
    third = _vc_third(pawn)
    m = _vc_muzzle(pawn, third)
    start = (m.X, m.Y, m.Z) if m is not None else (L.X, L.Y, L.Z + eye)
    if m is not None and not third:
        try:                                # a failure here never stops the shot
            start = _vc_view_point(pc, start)
        except Exception:  # noqa: BLE001
            _log_once("vc-view-err", "first-person muzzle correction failed: "
                      + traceback.format_exc().splitlines()[-1])
    aim = (L.X + view[0] * VC_AIM, L.Y + view[1] * VC_AIM, L.Z + eye + view[2] * VC_AIM)
    d = (aim[0] - start[0], aim[1] - start[1], aim[2] - start[2])
    n = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) or 1.0
    # the spawn node adds RelativeLocation rotated by his pawn's rotation (Behavior_SpawnProjectile.
    # SpawnChildProjectiles): the world offset is turned back into his frame
    w = (start[0] - L.X, start[1] - L.Y, start[2] - L.Z)
    pr = pawn.Rotation
    py, pp = pr.Yaw * math.pi / 32768.0, pr.Pitch * math.pi / 32768.0
    cy, sy, cp, sp = math.cos(py), math.sin(py), math.cos(pp), math.sin(pp)
    x1, y1 = w[0] * cy + w[1] * sy, -w[0] * sy + w[1] * cy          # undo yaw
    local = (x1 * cp + w[2] * sp, y1, -x1 * sp + w[2] * cp)          # undo pitch
    _vc["capture"] = []
    try:
        dreadnought._projectile(pawn, VC_PROJECTILE, (d[0] / n, d[1] / n, d[2] / n), local)
    finally:
        got, _vc["capture"] = _vc["capture"], None
    for proj in got:
        _vc_dress(proj)
    try:
        _vc_slot_play(pawn, "VengeanceCannon_Fire", False)
        _vc_flash(pawn, start, (d[0] / n, d[1] / n, d[2] / n))
        fire = _find("AkEvent", VC_FIRE_SOUND)              # TPS: WT_Vengeance_Cannon.FireSounds
        if fire is not None:
            pawn.PlayAkEvent(InSoundCue=fire, bNotReplicated=True)
        else:
            _log_once("vc-nofiresound", f"{VC_FIRE_SOUND} not resident")
    except Exception:  # noqa: BLE001
        pass
    _log_once("vc-fire", f"Vengeance Cannon fired from {'its muzzle' if m is not None else 'his eye'} "
                         f"({len(got)} shot captured)")


def _vc_flash_cleanup(now: float) -> None:
    """The first-person flashes' pool emitters back to the pool's render flags (owner-only, foreground and the arms'
    depth group off) once each is done: finished, handed to another user (another template) or VC_FLASH_RESET old.
    Left on, the pool gave them to whatever spawned next: Saint's jets (and Wolf's) drew owner-only, i.e. not at all."""
    from . import saint
    leaf = VC_FLASH.rsplit(".", 1)[-1]
    for path, at in list(_vc["fx1p"].items()):
        comp = _find("ParticleSystemComponent", path)
        if comp is not None:
            try:
                live = comp.Template is not None and comp.Template.Name == leaf and bool(comp.bIsActive)
                if live and now - at < VC_FLASH_RESET:
                    continue                    # still our flash, still playing
                saint.pool_render_reset(comp)
            except Exception:  # noqa: BLE001
                pass
        del _vc["fx1p"][path]


# The first break after a load (2026-11-01 report: "your first shield break after save/quit doesn't trigger Vengeance
# Cannon, only the 2nd and beyond"). Its trigger is BL2's native SkillDefinition.OnShieldDepletedAfterBeingFull, whose
# "was full" state is set when the shield FILLS; a pawn spawns with a full shield without filling, so its first break
# raised only the plain OnShieldDepleted. A pawn's first break that the native left alone raises the skill's event
# here (FireCustomEvent: the graph's own event, its own nodes); the native's flag is set from then on.
VC_SKILL = SKILLS + "VengeanceCannon"
VC_EVENT = "OnShieldDepletedAfterBeingFull"
VC_FIRST_WAIT = 0.15                    # s for the native event to come after the plain one
_vc_first = {"pawn": None, "done": False, "broke_at": 0.0, "native_at": 0.0}


@hook("WillowGame.WillowPawn:OnShieldDepleted", Type.POST, hook_identifier="wilhelm_vc_first_break")
def _shield_broke(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        pc = get_pc()
        if pc is None or obj != pc.Pawn:
            return
        from .dreadnought import pawn_key
        key = pawn_key(obj)
        if _vc_first["pawn"] != key:
            _vc_first.update(pawn=key, done=False)
        if not _vc_first["done"]:
            _vc_first["broke_at"] = time.monotonic()
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.SkillDefinition:OnShieldDepletedAfterBeingFull", Type.PRE, hook_identifier="wilhelm_vc_native_break")
def _native_break(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if obj.Name == "VengeanceCannon":
        _vc_first["native_at"] = time.monotonic()
        _vc_first["done"] = True        # the native counts this pawn's breaks itself now


def _vc_first_break(pc, now: float) -> None:
    broke = _vc_first["broke_at"]
    if not broke or now - broke < VC_FIRST_WAIT:
        return
    _vc_first["broke_at"] = 0.0
    if _vc_first["done"]:
        return
    _vc_first["done"] = True
    if _vc_first["native_at"] >= broke:
        return
    d = _find("SkillDefinition", VC_SKILL)
    if d is None or _grade(pc, VC_SKILL) <= 0:
        return
    d.FireCustomEvent(VC_EVENT, pc, None)
    _log_once("vc-first", "Vengeance Cannon: first shield break since he spawned raised its event (the native skips it)")


def vc_frame(pc) -> None:
    """From body's PlayerTick (Wilhelm only)."""
    try:
        now = time.monotonic()
        if _vc_first["broke_at"]:
            _vc_first_break(pc, now)
        if _vc["fx1p"]:
            _vc_flash_cleanup(now)
        if _vc.get("light_at"):                 # its own first test, before a pawn read every frame (2026-10-11 perf)
            _vc_light_tick(pc.Pawn)
        if _vc["idle_at"] and now >= _vc["idle_at"]:
            _vc["idle_at"] = 0.0
            _vc_idle(pc.Pawn)
        if _vc["hide_at"] and now >= _vc["hide_at"]:
            _vc["hide_at"] = 0.0
            comp = _vc_first_person(pc.Pawn, False) if pc.Pawn is not None else None
            if comp is not None:
                comp.SetHidden(True)
                _vc_fold(comp)
            _vc_fold(_vc_cannon(pc.Pawn) if pc.Pawn is not None else None)
        if not _vc_active(pc):
            # retracted while the skill is not running: once per pawn (a new pawn, a respawn). The pawn is compared
            # first: the walk for his body cannon ran every second after it was folded (2026-10-11 audit)
            pawn = pc.Pawn if not _vc["hide_at"] and now >= _vc.get("fold_check", 0.0) else None   # read 1/s
            if pawn is not None:
                _vc["fold_check"] = now + 1.0
                if _vc.get("folded") != pawn.Name:
                    body = _vc_cannon(pawn)
                    if body is not None and _vc_fold(body):
                        _vc["folded"] = pawn.Name
                        _log_once("vc-folded", "shoulder cannon retracted (skill not running)")
            return
        _vc["folded"] = None
        if not _vc.get("held"):
            return                              # the fire button (StartFire / StopFire): IsFiring() read false here
        now = time.monotonic()
        if now < _vc["next"]:                   # before the pawn / weapon reads (2026-10-11 perf: three a frame)
            return
        pawn = pc.Pawn
        if pawn is None or pawn.Weapon is None:
            return
        _vc["next"] = now + VC_INTERVAL * _vc_rate_scale(pc)
        _vc_fire(pc)
    except Exception:  # noqa: BLE001
        _log_once("vc-fail", "Vengeance Cannon failed: " + traceback.format_exc().splitlines()[-1])


def capture_projectile(obj) -> None:
    """From body's one WillowProjectile.PostBeginPlay hook (2026-10-11: there were three): the projectiles a cannon shot
    or a Death From Above blast spawns, captured while their spawn call runs (synchronous inside it)."""
    if _vc["capture"] is not None:
        _vc["capture"].append(obj)
    if _dfa["capture"] is not None:
        _dfa["capture"].append(obj)


# ---------------------------------------------------------------- Power Fist + roid shields
# Report (0.9.2): "Power Fist doesn't apply Roid shield damage." A roid shield's bonus is data, not native: its
# Roid_Shield_Skill (active while the shield is down) PostAdds D_Attributes.Shield.RoidMeleeDamage to the pawn's
# InstigatedMeleeDamageAddedBuff, and only Init_PlayerMeleeDamage reads that buff (its formula: 2.5 x
# Init_PlayerMeleeDamageBase + buff; BL2 and TPS identical). The normal punch's MeleeDefinition takes
# Init_PlayerMeleeDamage, so it has the bonus; Power Fist's (BehaviorData_PowerfistMeleeData, TPS as shipped) takes
# Init_PlayerSkillDamage x10, which has no buff term. The % melee bonuses (InstigatedMeleeDamageModifier: class mods,
# relics, skills) already applied to it: its damage source is WillowDmgSource_Melee, which the game scales natively.
# Fix: the punch's damage becomes its own formula, 10 x skill damage + the melee added buff (the roid bonus once,
# unscaled, as the normal punch adds it). Same data path as BL2's own melee; nothing dealt or changed in a hook.
FIST_MELEE_NODE = ("Behavior_MeleeAttack", "GD_Enforcer_Skills.Misc.SpecialMove_PowerFist_Master.Behavior_MeleeAttack_0")
MELEE_ADDED_BUFF = ("AttributeDefinition", "D_Attributes.DamageSourceModifiers.InstigatedMeleeDamageAddedBuff")
MELEE_MODIFIER = ("AttributeDefinition", "D_Attributes.DamageSourceModifiers.InstigatedMeleeDamageModifier")
ROID_DAMAGE = ("AttributeDefinition", "D_Attributes.Shield.RoidMeleeDamage")
PLAYER_MELEE = ("AttributeInitializationDefinition", "GD_Balance_HealthAndDamage.HealthAndDamage.Init_PlayerMeleeDamage")
FIST_INIT_NAME = "Init_PowerFistDamage_Wilhelm"
FIST_SCALE = 10.0                       # TPS: BehaviorData_PowerfistMeleeData.Damage, Init_PlayerSkillDamage x10


def _aid(const=0.0, attr=None, init=None, scale=1.0):
    """An AttributeInitializationData with every field set (make_struct zero-fills: scale would be 0)."""
    return unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=const, BaseValueAttribute=attr,
                                 InitializationDefinition=init, BaseValueScaleConstant=scale)


def _fist_melee_def():
    node = _find(*FIST_MELEE_NODE)
    return node.MeleeDefinition if node is not None else None


def keep_fist_damage() -> None:
    """From the 1 s tick (any character: the host evaluates the punch). Re-applied when his package (re)loads."""
    try:
        _keep_fist_damage()
    except Exception:  # noqa: BLE001
        _log_once("fist-dmg-fail", "Power Fist roid bonus failed: " + traceback.format_exc().splitlines()[-1])


# The roid bonus is our addition: TPS's own data gives Power Fist none, so it is a setting, off by default (user,
# 2026-10-14). Off: the punch keeps TPS's 10 x Init_PlayerSkillDamage (restored if it was switched on).
_fist_roid = {"option": None}


def make_fist_option():
    from mods_base import BoolOption
    from .customs import _on_change_kwarg

    def changed(_option, _value) -> None:
        keep_fist_damage()

    _fist_roid["option"] = BoolOption(
        "Power Fist uses Roid shields", False, "On", "Off",
        description="Adds a Roid shield's melee bonus to Power Fist punches. The Pre-Sequel doesn't.",
        **_on_change_kwarg(changed))
    return _fist_roid["option"]


def _fist_roid_on() -> bool:
    opt = _fist_roid["option"]
    return bool(opt is not None and opt.value)


def _keep_fist_damage() -> None:
    md = _fist_melee_def()
    if md is None:
        return
    dmg = md.Damage
    cur = dmg.InitializationDefinition
    ours = cur is not None and cur.Name == FIST_INIT_NAME
    if not _fist_roid_on():
        if ours:        # back to TPS's formula: the skill-damage init and scale our formula multiplied
            f = cur.ValueFormula
            md.Damage = _aid(init=f.Level.InitializationDefinition, scale=float(f.Multiplier.BaseValueConstant) or FIST_SCALE)
            _log_once("fist-dmg-off", "Power Fist damage: TPS's formula (roid shields setting off)")
        return
    if ours:
        return
    buff = _find(*MELEE_ADDED_BUFF)
    skill = cur if cur is not None else _find(*SKILL_DAMAGE)
    if buff is None or skill is None:
        _log_once("fist-dmg-missing", f"Power Fist roid bonus not set (buff {buff is not None}, skill {skill is not None})")
        return
    scale = float(dmg.BaseValueScaleConstant) or FIST_SCALE
    init = _find("AttributeInitializationDefinition", f"{md._path_name()}.{FIST_INIT_NAME}")
    if init is None:
        init = unrealsdk.construct_object("AttributeInitializationDefinition", md, FIST_INIT_NAME, 0, None)
    # BL2's own Init_PlayerMeleeDamage, shape for shape: Multiplier 2.5 (a constant), Level = the base damage's init,
    # Power 1, Offset = the melee added buff (Startup.upk, 2026-11-01). The first build put the skill damage in the
    # Multiplier and a constant 1 in Level, and a roid punch did 10.9 million at level 30: the fist's ~3.2k times the
    # roid's ~3.4k, not their sum (user's test, 2026-11-01)
    f = init.ValueFormula
    f.bEnabled = True
    f.Multiplier = _aid(const=scale)                # Multiplier x Level ^ Power + Offset
    f.Level = _aid(init=skill)
    f.Power = _aid(const=1.0)
    f.Offset = _aid(attr=buff)
    init.ValueFormula = f
    md.Damage = _aid(init=init)
    _log_once("fist-dmg", f"Power Fist damage: {scale:g} x {skill.Name} + {buff.Name} (roid shields)")


def _attr(path, ctx):
    a = _find(*path)
    if a is None or ctx is None:
        return None
    r = a.GetValue(ctx)
    return float(r[0] if isinstance(r, tuple) else r)


def melee_probe(pc) -> list:
    """`enforcer melee`: the punch numbers, to compare with and without the shield, Power Fist ready or not."""
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        return ["no pawn"]
    ev = unrealsdk.find_class("AttributeInitializationDefinition").ClassDefaultObject

    def ev_data(data) -> float:
        r = ev.EvaluateInitializationData(InitializationData=data, ContextSource=pawn)
        return float(r[0] if isinstance(r, tuple) else r)

    out = []
    try:
        buff, mod = _attr(MELEE_ADDED_BUFF, pawn), _attr(MELEE_MODIFIER, pawn)
        try:
            roid = _attr(ROID_DAMAGE, pawn)
        except Exception:  # noqa: BLE001
            roid = None
        shield = "?"
        try:
            shield = f"{float(pawn.GetShieldStrength()):.0f}/{float(pawn.GetMaxShieldStrength()):.0f}"
        except Exception:  # noqa: BLE001
            pass
        out.append(f"shield {shield}; roid shield bonus (RoidMeleeDamage) {roid if roid is None else round(roid)}; "
                   f"melee added buff now {buff if buff is None else round(buff)} (the roid bonus while the shield is "
                   f"down); melee % modifier {mod if mod is None else round(mod, 3)} (the game applies it after)")
        normal = _find(*PLAYER_MELEE)
        if normal is not None:
            out.append(f"normal punch (Init_PlayerMeleeDamage = 2.5 x base + buff): {ev_data(_aid(init=normal)):.0f}")
        skill = _find(*SKILL_DAMAGE)
        md = _fist_melee_def()
        if md is None:
            out.append("Power Fist punch data not resident")
        else:
            cur = md.Damage.InitializationDefinition
            ours = cur is not None and cur.Name == FIST_INIT_NAME
            sk = ev_data(_aid(init=skill, scale=FIST_SCALE)) if skill is not None else 0.0
            out.append(f"Power Fist: {ev_data(md.Damage):.0f} = {FIST_SCALE:g} x skill damage {sk:.0f}"
                       + (f" + buff {buff:.0f}" if ours and buff is not None else "")
                       + f" (roid bonus {'included' if ours else 'NOT included: ' + (cur.Name if cur else 'None')}); "
                       f"Power Fist grade {_grade(pc, POWER_FIST)}")
    except Exception:  # noqa: BLE001
        out.append("failed: " + traceback.format_exc().splitlines()[-1])
    return out


# ---------------------------------------------------------------- Death From Above
# TPS: +100 radius a grade to his Slam (PlayerEvents_Enforcer's 'Slam' sequence; BL2 has no slam). The user's version
# (2026-10-10): an explosive nova on every melee hit, radius 300 + 100 / grade, damage 1x skill damage (ranks: radius
# only, user 2026-10-10)
# (TPS's Init_PlayerSkillDamage, in his package). The blast is the engine's: one of his own explosive projectiles
# (Omega Strike's child, Explosion_ExplosiveMaster_Loader_RPG) fired into the ground at his feet from the next tick,
# its Damage / DamageRadius set (its Explode reads ProjectileDamageRadius x 1.2). Never damage dealt from Python:
# a kill inside such a call froze the game in the Extra Skill Trees mod.
DEATH_FROM_ABOVE = SKILLS + "DeathFromAbove"
DFA_PROJECTILE = "GD_Enforcer_Skills.Projectiles.Projectile_OmegaStrike_Child"
SKILL_DAMAGE = ("AttributeInitializationDefinition",
                "WilhelmCopy_GD_Balance_HealthAndDamage.HealthAndDamage.Init_PlayerSkillDamage")
DFA_RADIUS_BASE, DFA_RADIUS_PER_GRADE, DFA_EXPLODE_SCALE = 300.0, 100.0, 1.2
# its damage grows with the ranks as well (user, 2026-11-01: "increase the damage, it kinda sucks without it"; ranks
# were radius only): skill damage x this x rank, 1x at rank 1 up to 5x at rank 5 (Power Fist is 10x)
DFA_DAMAGE_PER_GRADE = 1.0
MELEE_SOURCES = ("WillowDmgSource_Melee", "WillowDmgSource_MeleeWithBlade")
# The blast hurt Wilhelm (user, 2026-10-13). The child's Behavior_Explode passes ITSELF as the damage causer
# (PlayExplosion(..., IDamageCauser(self), bCanDamageFriendlies, ...)), and damage a pawn deals itself is scaled by the
# causer's GetInstigatorSelfDamageScale: the node's InstigatorSelfDamageScale, left at the class default 1.0 (in TPS
# the instigator is Wolf, so it never mattered). 0 = no self-damage; bCanDamageFriendlies stays False (allies safe).
# Kill credit is unchanged (instigator is still his pawn). Wolf's Omega Strike shares the node; it only spares Wolf.
DFA_EXPLODE_NODE = DFA_PROJECTILE + ".BehaviorProviderDefinition_0.Behavior_Explode_1"
_dfa = {"due": False, "capture": None}


def _dfa_no_self_damage() -> None:
    node = _find("Behavior_Explode", DFA_EXPLODE_NODE)
    if node is None:
        _log_once("dfa-node", "Death From Above: explode node not resident (self-damage scale not set)")
        return
    if float(node.InstigatorSelfDamageScale) != 0.0:
        node.InstigatorSelfDamageScale = 0.0
    if node.bCanDamageFriendlies:
        node.bCanDamageFriendlies = False


def _dfa_nova(pc) -> None:
    from . import dreadnought
    g = _grade(pc, DEATH_FROM_ABOVE)
    pawn = pc.Pawn
    if g <= 0 or pawn is None:
        return
    init = _find(*SKILL_DAMAGE)
    damage = 0.0
    if init is not None:
        ev = unrealsdk.find_class("AttributeInitializationDefinition").ClassDefaultObject
        data = unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=1.0, BaseValueAttribute=None,
                                     InitializationDefinition=init, BaseValueScaleConstant=1.0)
        r = ev.EvaluateInitializationData(InitializationData=data, ContextSource=pawn)
        damage = float(r[0] if isinstance(r, tuple) else r) * DFA_DAMAGE_PER_GRADE * g
    radius = DFA_RADIUS_BASE + DFA_RADIUS_PER_GRADE * g
    _dfa_no_self_damage()
    _dfa["capture"] = []
    try:
        dreadnought._projectile(pawn, DFA_PROJECTILE, (0.0, 0.0, -1.0), (0.0, 0.0, 0.0))
    finally:
        got, _dfa["capture"] = _dfa["capture"], None
    for proj in got:
        try:
            proj.Damage = damage
            proj.DamageRadius = radius / DFA_EXPLODE_SCALE
            proj.OverrideInstigatorSelfDamageScale = 0.0     # the projectile as causer (belt and braces)
            proj.bCauseRadiusDamageToInstigator = False
        except Exception:  # noqa: BLE001
            _log_once("dfa-dress-fail", "nova setup failed: " + traceback.format_exc().splitlines()[-1])
    _log_once("dfa", f"Death From Above nova: {damage:.0f} damage, radius {radius:.0f} ({len(got)} blast)")


def dfa_frame(pc) -> None:
    """From body's PlayerTick: the nova a melee hit asked for (never inside the damage call)."""
    if not _dfa["due"]:
        return
    _dfa["due"] = False
    try:
        _dfa_nova(pc)
    except Exception:  # noqa: BLE001
        _log_once("dfa-fail", "Death From Above failed: " + traceback.format_exc().splitlines()[-1])


MELEE_LOG_LIMIT = 8
_melee_log = {"n": 0}


def _log_melee_hit(pc, enemy, args) -> None:
    """His first melee hits of a session, with what landed (roid + Power Fist report, 2026-11-01: "the damage of
    Power Fist and roid seem to multiply"): the numbers to compare with `enforcer melee`."""
    if _melee_log["n"] >= MELEE_LOG_LIMIT:
        return
    _melee_log["n"] += 1
    try:
        causer = args.DamageCauser
        fist = _fist_melee_def()
        buff = _attr(MELEE_ADDED_BUFF, pc.Pawn)
        mod = _attr(MELEE_MODIFIER, pc.Pawn)
        _log(f"melee hit {_melee_log['n']}: {int(args.Damage)} damage to {enemy.Name} (health now "
             f"{float(enemy.GetHealth()):.0f} of {float(enemy.GetMaxHealth()):.0f}); {args.DamageType.Name}, causer "
             f"{causer.Class.Name if causer is not None else None}; Power Fist ready {_fist_ready(pc)}; melee added "
             f"buff {buff if buff is None else round(buff)}, melee % modifier {mod if mod is None else round(mod, 3)}; "
             f"fist formula {'ours (+ roid)' if fist is not None and fist.Damage.InitializationDefinition is not None and fist.Damage.InitializationDefinition.Name == FIST_INIT_NAME else 'TPS'}")
    except Exception:  # noqa: BLE001
        _log("melee hit: " + traceback.format_exc().splitlines()[-1])


def _fist_ready(pc):
    try:
        return int(pc.Pawn.IsSkillListeningForMeleeOverrideEvent) if hasattr(pc.Pawn, "IsSkillListeningForMeleeOverrideEvent") else "?"
    except Exception:  # noqa: BLE001
        return "?"


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.POST, hook_identifier="wilhelm_dfa_melee")
def _dfa_hit(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        dt = args.DamageType
        if dt is None or dt.Name not in MELEE_SOURCES:
            return
        inst = args.InstigatedBy
        pc = get_pc()
        if inst is None or pc is None or inst != pc or not character.is_wilhelm(pc):
            return
        _log_melee_hit(pc, obj, args)
        _dfa["due"] = True
    except Exception:  # noqa: BLE001
        pass


HOOKS = [_shield_broke, _native_break, _dfa_hit, _standin_built, _menu_mesh, _menu_view, _menu_cam, _menu_skills, _menu_skill_act, _standin_customized,
         _standin_init, _can_sprint, _keep_sprint, _fire_started, _fire_stopped, _switch_flipped]
