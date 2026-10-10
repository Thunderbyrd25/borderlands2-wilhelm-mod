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
  the fist (`wilhelm standin`, 2026-10-09). On every copy of his body the arm part wears the fist mesh (shoulder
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
UPGRADE_LINE = "VOBD_PL_Upgrade"
_voice = {"pawn": None, "level": None}
_logged = set()


def _log_once(key: str, msg: str) -> None:
    if key not in _logged:
        _logged.add(key)
        character.diag("cybercommando: " + msg)


def _find(cls, path):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _grade(pc, path) -> int:
    d = _find("SkillDefinition", path)
    return int(pc.GetSkillGradeByDef(d)) if d is not None else 0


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
                # a part attached mid-menu (the skill's own switch flip when Power Fist is bought there) misses its
                # body's owner-no-see and draw flags: the world body's fist floated under his hand (2026-10-09)
                if name in ARM_PARTS + LEG_PARTS + (SHOULDER, "Skel_VengeanceCannon"):
                    for f in ("bOwnerNoSee", "bOnlyOwnerSee"):
                        try:
                            if getattr(c, f) != getattr(body, f):
                                setattr(c, f, getattr(body, f))
                                changed.append(f"{body.Name} {name} {f}")
                        except Exception:  # noqa: BLE001
                            pass
                    try:
                        if int(c.DepthPriorityGroup) != int(body.DepthPriorityGroup):
                            c.SetDepthPriorityGroup(int(body.DepthPriorityGroup))
                            changed.append(f"{body.Name} {name} depth group")
                    except Exception:  # noqa: BLE001
                        pass
        except Exception:  # noqa: BLE001
            _log_once("copies-fail", "body copies failed: " + traceback.format_exc().splitlines()[-1])
    return changed


def augment_level(pc) -> int:
    return sum(1 for leaf, _sw in AUGMENTS if _grade(pc, SKILLS + leaf) > 0)


def keep_voice(pc, why: str) -> None:
    """His voice filter for his augment count, posted when his pawn or the count changes."""
    pawn = pc.Pawn
    if pawn is None:
        return
    level = augment_level(pc)
    path = pawn._path_name()
    if _voice["pawn"] == path and _voice["level"] == level:
        return
    first = _voice["pawn"] != path
    went_up = not first and _voice["level"] is not None and level > _voice["level"]
    _voice.update(pawn=path, level=level)
    ev = _find("AkEvent", VOICE + VOICE_BY_LEVEL[min(level, 3)])
    if ev is None:
        _log_once("voice-missing", f"{VOICE}{VOICE_BY_LEVEL[min(level, 3)]} not resident: no voice upgrade")
        return
    from . import audio
    audio.bind("voice upgrade")
    pawn.PlayAkEvent(InSoundCue=ev, bNotReplicated=True)
    _log_once(f"voice:{level}", f"voice upgrade level {level} ({why})")
    if went_up:
        from . import voice
        voice.trigger(pawn, UPGRADE_LINE)


def tick(pc) -> None:
    """From body's 1 s tick (Wilhelm only)."""
    try:
        keep_voice(pc, "tick")
    except Exception:  # noqa: BLE001
        _log_once("voice-fail", "voice upgrade failed: " + traceback.format_exc().splitlines()[-1])
    try:
        pawn = pc.Pawn
        if pawn is not None:
            changed = dress_body_copies(pawn, _grade(pc, POWER_FIST) > 0, _grade(pc, SKILLS + "ShockAbsorbers") > 0)
            if changed:
                _log_once("copies:" + ";".join(changed), "augments on his body copies: " + "; ".join(changed))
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


def dress_standin(standin, why: str) -> None:
    if standin.PlayerMeshComp is None or not _standin_is_wilhelm(standin):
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
    _log_once("standin:" + ",".join(done), f"stand-in augments ({why}): {', '.join(done)}; parts {shown}")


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
    """Console test (`wilhelm standin`): every live stand-in, found by one scan."""
    out = []
    for si in unrealsdk.find_all("PlayerStandIn"):
        if si.Name.startswith("Default__"):
            continue
        try:
            mesh = si.PlayerMeshComp.SkeletalMesh if si.PlayerMeshComp is not None else None
            out.append(f"{si.Name} body {mesh.Name if mesh else None} Wilhelm {_standin_is_wilhelm(si)}")
            _logged.discard(next((k for k in list(_logged) if k.startswith("standin:")), ""))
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


def _dress_pawn(pawn, why: str) -> None:
    pc = pawn.Controller
    if pc is None or not character.is_wilhelm(pc):
        return
    changed = dress_body_copies(pawn, _grade(pc, POWER_FIST) > 0, _grade(pc, SKILLS + "ShockAbsorbers") > 0)
    if changed:
        _log_once("menu:" + ";".join(changed), f"augments on his body copies ({why}): " + "; ".join(changed))


# the menu copy exists while the status menu shows him, and the player tick does not run there: dressed from the
# menu's own calls (its visibility, the status-menu switch, and the menu camera each frame, at most 4 times a second)
_menu_next = [0.0]


@hook("WillowGame.WillowPlayerPawn:SetMenuMeshVisibility", Type.POST, hook_identifier="wilhelm_menu_mesh_augments")
def _menu_mesh(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        _dress_pawn(obj, "menu mesh shown")
    except Exception:  # noqa: BLE001
        _log_once("menu-mesh-fail", "menu copy augments failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPlayerPawn:OnSetViewingStatusMenu", Type.POST, hook_identifier="wilhelm_menu_view_augments")
def _menu_view(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        _dress_pawn(obj, "status menu")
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
            _dress_pawn(pc.Pawn, "skills changed")
            if character.is_wilhelm(pc):
                keep_voice(pc, "skills changed")
    except Exception:  # noqa: BLE001
        _log_once("menu-skill-fail", "skills-screen augments failed: " + traceback.format_exc().splitlines()[-1])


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
_shock = {"pc": None, "until": 0.0, "on": False}


def _shock_on(pc) -> bool:
    """His Shock Absorbers grade, re-read at most once a second (these checks run every frame while he sprints)."""
    now = time.monotonic()
    key = pc._path_name()
    if _shock["pc"] != key or now >= _shock["until"]:
        _shock.update(pc=key, until=now + 1.0,
                      on=character.is_wilhelm(pc) and _grade(pc, SHOCK_ABSORBERS) > 0)
    return _shock["on"]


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
        firing = bool(obj.Weapon is not None and obj.Weapon.IsFiring())
        if firing != _shock.get("firing"):
            _shock["firing"] = firing
            _fire_sprint(pc, firing)
    except Exception:  # noqa: BLE001
        pass
    return Block, True


FIRE_SPRINT_NODE = "FireWhileSprintingSwitch"
FIRE_SPRINT_BLEND = 0.15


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
        n.SetBlendTarget(1.0 if on else 0.0, FIRE_SPRINT_BLEND)
    return len(nodes)


@hook("WillowGame.WillowPlayerController:StartFire", Type.POST, hook_identifier="wilhelm_shock_raise")
def _fire_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        if obj.bInSprintState and _shock_on(obj):
            n = _fire_sprint(obj, True)
            _log_once(f"shock-raise{n}", f"Shock Absorbers: firing on the run, {n} FireWhileSprintingSwitch node(s) -> TRUE")
    except Exception:  # noqa: BLE001
        _log_once("shock-raise-fail", "gun raise failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPlayerController:StopFire", Type.POST, hook_identifier="wilhelm_shock_lower")
def _fire_stopped(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        if _shock_on(obj):
            _fire_sprint(obj, False)
    except Exception:  # noqa: BLE001
        pass


HOOKS = [_standin_built, _menu_mesh, _menu_view, _menu_cam, _menu_skills, _menu_skill_act, _standin_customized,
         _standin_init, _can_sprint, _keep_sprint, _fire_started, _fire_stopped]
