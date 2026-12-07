"""
Gate 3: Saint as his own actor in the world, as in TPS (user, 2026-10-06: "lets try 2"; the mounted Saint before it
could not be the source of his heal beam).

TPS's Saint is an OzSupportDrone (a WillowInteractiveObject) whose native physCustom flies him around sockets on
Wilhelm; BL2 has no such class. Here he is a plain Engine.SkeletalMeshActorSpawnable spawned beside Wilhelm while one
of this player's Wolves is out, dressed from the pawn's menu Saint (SkeletalMeshComponent_174: his mesh, BL2-grafted
material, AnimSets) with TPS's AnimTree_SupportDrone and the IO's scale 0.3 (tps_re_saint.md R10.1), no collision.

Movement is TPS's own (Leon's reverse-engineering of OzSupportDrone.physCustom / ChooseOffset, R2-R5; see the
functions below), computed every frame in world space. The actor is moved by the engine, not by Python (SetLocation /
SetRotation / SetPhysics have native indices, which Python calls drop): it is in PHYS_Projectile (the Physics field
written directly) and its Velocity is set each frame to reach TPS's next position in one tick; its Rotation field is
written (he faces Wilhelm, pitch +-5 degrees). No geometry / line-of-sight socket tests (traces have native indices;
TPS's Saint has no collision either).

Lifetime: spawned when Wolf appears, destroyed (Behavior_Destroy, a script wrapper of the native Destroy; LifeSpan as
fallback) when Wolf is gone, and before any map change (GameInfo.PreCommitMapChange: spawned actors survive fast travel
under the persistent Loader world, the Jack mod's lesson). Tracked by path name only. His sounds (R10.2): Jet_Digi_Start
on spawn, Jet_End_Saint on destroy, posted on him. His heal (Skill_SupportDroneHealthRegen) runs on Wilhelm while he is
out, with his heal beam from the "Eye" socket on the target (the beam section below).
"""
import math
import random
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character, diag, oplevel, wolf

MENU_SAINT = ("SkeletalMeshComponent", "GD_Enforcer_Streaming.Pawn_Enforcer.SkeletalMeshComponent_174")
SAINT_TREE = ("WillowAnimTree", "GD_SupportDrone.Anims.AnimTree_SupportDrone")
SAINT_SCALE = 0.3
SAINT_TAG = "WilhelmSaint"
SAINT_MESH = "Skel_Wilhelm_SupportDrone"        # how he is found again (_saints)
HEAL_SKILL = ("SkillDefinition", "GD_Enforcer_Skills.ActionSkill.Skill_SupportDroneHealthRegen")
SOUND_IN, SOUND_OUT = "Ak_Play_Mon_Probe_Jet_Digi_Start", "Ak_Play_Mon_Probe_Jet_End_Saint"
# his exit without Zero Hour (ServerDestroySupportDrone: this particle at DrawScale 0.5, then Behavior_Destroy)
EXIT_FX = ("ParticleSystem", "WilhelmCopy_FX_CREA_Constructor.Particles.Digistruct_Completed_Part")
EXIT_FX_SCALE = 0.5
# his body's particles: IO_SupportDrone.BodyComposition (ParticleSystemComponent_318..322): template, mesh socket,
# Translation / Rotation in socket space, Scale x Scale3D, the 'Color' instance parameter. Mesh space is scaled by
# SAINT_SCALE as the attached components were in TPS. Pool emitters moved onto the sockets every frame (runtime-attached
# components crash at teardown).
BODY_FX = (
    ("WilhelmCopy_FX_CREA_Drone.Particles.Part_Drone_Reflective_Shield_Small_On", "Root", (0.0, 0.0, 66.5), (0, 0, 0),
     1.0, (1.0, 0.1, 0.1)),
    ("WilhelmCopy_FX_CREA_EXPLoader.Particles.Part_Loader_EyeGlow", "FX_Eye", (1.06, 0.0, 0.0), (0, 0, 0), 0.75,
     (0.2, 2.0, 2.0)),
    ("WilhelmCopy_FX_CREA_Drone.Particles.Part_Probe_HoverJet_Loop", "FX_Jet", (-11.75, 1.75, 1.68), (-15964, 0, 0),
     0.25, None),
    ("WilhelmCopy_FX_CO_Enforcer.Particles.PS_Saint_HoverJet", "S_FrontWing_L", (-39.24, -40.54, -53.93), (0, 0, 0),
     1.0, None),
    ("WilhelmCopy_FX_CO_Enforcer.Particles.PS_Saint_HoverJet", "S_FrontWing_R", (40.40, 42.84, 49.74), (32768, 0, 0),
     1.0, None),
)
# his heal beam (Skill_SupportDroneHealthRegen's BPD, tps_re_saint.md R9.5): Behavior_FireBeam with
# GD_ProbeShared.FiringModes.FireMode_ProbeShared_Shield (EWWFT_Beam, LBL_Always, PartSysTemplate Part_Drone_ShieldBeam;
# BL2 has both, the particle is BL2's copy) from his "Eye" to Wilhelm's "SnapZoom", on while the skill runs (TPS's
# constraints: alive, not in FFYL, below full health). Drawn as the Jack mod draws its beams: a pool emitter whose beam
# emitters get source / target / end points every frame.
BEAM_FX = ("ParticleSystem", "WilhelmCopy_FX_MysteryMeat.Particles.GameData.Part_Drone_ShieldBeam")
BEAM_FROM, BEAM_TO = "Eye", "SnapZoom"
PHYS_PROJECTILE = 6
# a pawn ignores PHYS_Projectile (the pawn Saint sat where he spawned, 2026-10-07): PHYS_Flying, Wolf's own mode. Its
# velocity step keeps the speed along Acceleration's direction and clamps to AirSpeed, so Acceleration points along the
# wanted velocity (tiny) and AirSpeed sits above anything physCustom asks for.
PHYS_FLYING = 4
PAWN_AIR_SPEED = 5000.0
# Saint as a pawn (2026-10-07, user: "AI pawn"): BL2 draws the crosshair target panel (level, "<player>'s Saint", green
# bar; TPS's) only for ITargetable actors. Spawned from Wolf's permanent archetype (a player-side flying drone pawn), no
# controller (no AI), Saint's look, an AIClass copy named "Saint" (WillowAIPawn.GetTargetName: AIClass.DefaultDisplayName
# then MasteredDisplayName "%s's %n" from PlayerMasterPRI), Wolf's level (oplevel.pet_level), damage blocked.
AS_PAWN = True
SAINT_AICLASS = "AIClass_WilhelmSaint"
SAINT_NAME = "Saint"
SAINT_HEALTH = 1000.0
# still after he appears: his 1 s digistruct-in and then until Wolf is up (Wolf: ~0.4 s to his burst + his AI's 1.5 s
# intro); in TPS Wolf comes online first, then Saint (user's side-by-side, 2026-10-07)
SUMMON_HOLD = 2.0
# his digistruct-in: TPS's own Digistruct_In_Saint (1 s, p_DigiStructEnable 1->0, p_DigistructThreshold 1->10 in world
# space), minus its OverrideMaterial (his ethereal TPS material, which BL2 cannot shade): the curves run on his current
# BL2 Master_Player material (BL2 digistructs players at New-U with the same parameters). Wolf's Digistruct_JackProbe
# stood in first and did not look like TPS (2026-10-08)
DIGI_IN = ("CoordinatedEffectDefinition", "WilhelmCopy_GD_CoordinatedEffects.Digistruct_In_Saint")
# the drones' digistruct-in effects and TPS's durations; DIGI_SCALE multiplies them (both ran far longer than TPS's in
# BL2, user 2026-10-08: tuned live with `enforcer digi <scale>`)
DIGI_EFFECTS = {"WilhelmCopy_GD_CoordinatedEffects.Digistruct_In_Saint": 1.0,
                "WilhelmCopy_GD_CoordinatedEffects.Digistruct_JackProbe": 4.0}
DIGI_SCALE = 0.33                        # matched to TPS by eye (user, 2026-10-08)


def apply_digi_scale(scale: float = None) -> str:
    """Both effects' EffectDuration = TPS's x scale (kept for the session; re-applied every cast)."""
    global DIGI_SCALE
    if scale is not None:
        DIGI_SCALE = scale
    out = []
    for path, tps in DIGI_EFFECTS.items():
        e = _find("CoordinatedEffectDefinition", path)
        if e is not None:
            e.EffectDuration = tps * DIGI_SCALE
            out.append(f"{path.rsplit('.', 1)[-1]} {e.EffectDuration:g} s")
    return f"digistruct scale {DIGI_SCALE:g}: " + (", ".join(out) or "effects not resident")
# Wolf's digistruct-out: his desummon anims fire TPS's Digistruct_Out_Probe (StartDigistruct, 0.23-0.9 s in), whose
# OverrideMaterial (Mati_Wilhelm_CombatDrone_DigistructOut on Master_CreatureDigistruct, a path BL2 cooks with other
# shaders) is not shipped, so its curves (tuned for that master: threshold 3 -> 7 in world space) ran on his ethereal
# material and showed nothing (user: the anim plays, no dissolve, 2026-10-09). It is pointed at his ethereal material
# with Saint's digistruct-in curves reversed (enable 0 -> 1, threshold 10 -> 1), TPS's 0.7 s
DIGI_OUT = ("CoordinatedEffectDefinition", "WilhelmCopy_GD_CoordinatedEffects.Digistruct_Out_Probe")
WOLF_MATERIAL = ("MaterialInstanceConstant", "Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_CombatDrone")
DIGI_OUT_CURVES = {"p_DigiStructEnable": (0.0, 1.0), "p_DigistructThreshold": (10.0, 1.0)}
DIGI_OUT_SECONDS = 0.7


def prepare_digi_out() -> str:
    """His desummon anims' own Digistruct_Out_Probe emptied (no curves, no override): it reached nothing, and when it
    ended it put his material back, so he reappeared after the tick's dissolve (user, 2026-10-09). Idempotent."""
    effect = _find(*DIGI_OUT)
    if effect is None:
        return "Wolf's digistruct-out: effect not resident"
    if len(effect.MaterialScalarParameters) == 0 and effect.OverrideMaterial is None:
        return "already set"
    effect.MaterialScalarParameters = []
    effect.OverrideMaterial = None
    return "Wolf's desummon anims' digistruct effect emptied (the tick dissolves him)"


# The coordinated effect never reached his mesh: it draws a per-pawn MaterialInstanceConstant (parent his
# Mati_Wilhelm_CombatDrone), made at spawn, and the effect's override showed nothing on it (2026-10-09, `enforcer
# digiout`). So the curves are driven on the mesh's own instances from the tick (the Jack mod's clone dissolve:
# p_DigistructToggle 1 and the ramp), from his StartDigistruct time to his removal
_digi_out = {}          # mesh MIC path -> (start, seconds)


def digistruct_out(actor, seconds: float = None) -> str:
    if actor is None:
        return "no Wolf"
    seconds = seconds or DIGI_OUT_SECONDS
    mesh = actor.Mesh
    n = 0
    for i in range(int(mesh.GetNumElements())):
        m = mesh.GetMaterial(i)
        if m is not None and m.Class.Name == "MaterialInstanceConstant" and m.Outer is not None                 and m.Outer.Name == mesh.Name:
            _digi_out[m._path_name()] = (time.monotonic(), seconds)
            n += 1
    return f"digistruct-out on {actor.Name}: {n} material(s) over {seconds:g} s"


def digi_out_tick() -> None:
    if not _digi_out:
        return
    now = time.monotonic()
    for path, (start, seconds) in list(_digi_out.items()):
        m = _find("MaterialInstanceConstant", path)
        if m is None:
            _digi_out.pop(path, None)
            continue
        frac = min(1.0, (now - start) / seconds)
        en, th = DIGI_OUT_CURVES["p_DigiStructEnable"], DIGI_OUT_CURVES["p_DigistructThreshold"]
        try:
            m.SetScalarParameterValue(ParameterName="p_DigistructToggle", Value=1.0)
            m.SetScalarParameterValue(ParameterName="p_DigiStructEnable", Value=en[0] + (en[1] - en[0]) * frac)
            m.SetScalarParameterValue(ParameterName="p_DigistructThreshold", Value=th[0] + (th[1] - th[0]) * frac)
        except Exception:  # noqa: BLE001
            _digi_out.pop(path, None)
            continue
        if frac >= 1.0 and now - start > seconds + 15.0:
            _digi_out.pop(path, None)       # held at the end until he is gone (the MIC goes with him); 15 s cap


THROWN_WAIT = 1.5                        # seconds the tick waits for his spawner's burst before spawning him itself
SAINT_SPAWNER = "Projectile_SaintSpawner"
SAINT_NAME_TAG = "WilhelmCopy_GD_Cork_Dialog_Friend_PA.Names.DialogName_PersonalAssistant2"
RF_ROOTSET = 0x4000
# his pawn's SocketComponent_226..233 Translations (pawn space: X forward, Y right, Z up)
TO_FOLLOW = ((13.83, -150.24, 92.0), (47.64, 195.77, 92.0), (144.46, -60.76, 140.25), (140.32, 109.44, 128.5),
             (199.07, 0.0, 172.75))
ZOOM = ((-118.58, -83.47, 92.0), (-121.54, 151.71, 92.0), (-23.35, -0.32, 186.75))
# IO_SupportDrone + Default__OzSupportDroneDefinition (tps_re_saint.md section 0)
OFFSET_MIN, OFFSET_MAX = 100.0, 800.0
REACH = 35.0
RADIUS_SPEED = 250.0
MAX_SPEED = 800.0
ACCEL, DECEL = 35.0, 15.0
REACHED_ALPHA = 2.0
ROT_ALPHA = 2.0
PITCH_LIMIT = int(5.0 * 182.04445)
CHANGE_DELAY = 2.5
TO_RAD = 2.0 * math.pi / 65536.0
# skill_on: False until his action skill starts (and again at every map change). It was absent at session start and
# popped at map change, and the 1 s tick then fell back to _wolf_out, a find_all over every AI pawn each second until
# the first cast: 10-17 ms a second (2026-10-11 audit)
_state = {"actor": None, "logged": set(), "broken": False, "heal": "not tried", "m": None, "sounds": {},
          "spawn_failed": 0, "skill_on": False}


def _log(msg: str) -> None:
    character.diag(f"saint: {msg}")


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        _log(msg)


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _mesh(actor):
    """His SkeletalMeshComponent: a pawn's Mesh, else the mesh actor's."""
    m = getattr(actor, "Mesh", None)
    return m if m is not None else actor.SkeletalMeshComponent


def is_saint(actor) -> bool:
    try:
        m = _mesh(actor)
        return m is not None and m.SkeletalMesh is not None and m.SkeletalMesh.Name == SAINT_MESH
    except Exception:  # noqa: BLE001
        return False


def _saints() -> list:
    """Every live Saint: a SkeletalMeshActorSpawnable showing his mesh. (Tracking him by path name failed: find_object
    did not find the spawned actor again, so every tick spawned another and none was removed, 2026-10-06; BL2's actors
    expose no Tag to Python, 2026-10-07.)"""
    out = []
    found = list(unrealsdk.find_all("WillowAIPawn")) + list(unrealsdk.find_all("SkeletalMeshActorSpawnable"))
    for a in found:
        try:
            if a.Name.startswith("Default__") or a.bDeleteMe:
                continue
            ours = a.Name == _state.get("actor")           # the last one spawned, by name
            if is_saint(a):
                ours = True
            elif a.Class.Name != "SkeletalMeshActorSpawnable":
                continue                                   # a pawn is ours only by his mesh
            if not ours:
                try:
                    ours = a.Owner is not None and a.Owner.Name == _state.get("owner")   # spawned by Wilhelm's pawn
                except Exception:  # noqa: BLE001
                    pass
            if ours:
                out.append(a)
        except Exception:  # noqa: BLE001
            continue
    return out


def _actor():
    """The one Saint (extras, if any, are removed). A full object scan (find_all twice): the 1 s tick only. Every
    frame ran it and the game dropped to 10-35 fps (2026-10-07); frames use _current()."""
    saints = _saints()
    if not saints:
        _state.update(actor=None, path=None)
        return None
    for extra in saints[1:]:
        _log(f"extra Saint {extra.Name} removed: {_kill(extra)}")
    _state["actor"] = saints[0].Name
    _remember(saints[0])
    return saints[0]


def _remember(actor) -> None:
    try:
        _state["path"] = (actor.Class.Name, actor._path_name())
    except Exception:  # noqa: BLE001
        _state["path"] = None


SAINT_CHECK = 0.25        # how often _current re-reads his mesh (four engine reads) to be sure the path is still him


def _current():
    """Per frame: Saint by his remembered path (one hash lookup), checked to still be him: bDeleteMe every call, his
    mesh (is_saint) on a new path and then every SAINT_CHECK s (2026-10-11 perf: those reads ran every frame)."""
    path = _state.get("path")
    if not path:
        return None
    a = _find(*path)
    try:
        if a is None or a.bDeleteMe:
            return None
        now = time.monotonic()
        if _state.get("saint_ok_path") != path or now >= _state.get("saint_ok_until", 0.0):
            if not is_saint(a):
                _state["saint_ok_path"] = None
                return None
            _state["saint_ok_path"] = path
            _state["saint_ok_until"] = now + SAINT_CHECK
    except Exception:  # noqa: BLE001
        return None
    return a


def _wolf_out(pc) -> bool:
    """A live Wolf whose master is this player (`enforcer saint` only: a walk of the level's pawn list)."""
    me = {pc.Name}
    try:
        if pc.Pawn is not None:
            me.add(pc.Pawn.Name)
    except Exception:  # noqa: BLE001
        pass
    for pawn in wolf.wolves_in(pc.WorldInfo):
        try:
            master = pawn.PlayerMaster
            if master is None or master.Name in me:      # unset master: single player, his own
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _vec(x, y, z):
    return unrealsdk.make_struct("Vector", X=x, Y=y, Z=z)


def _rot(p, y, r=0):
    return unrealsdk.make_struct("Rotator", Pitch=int(p), Yaw=int(y), Roll=int(r))


# Reused structs for the per-frame writes (plain data, never UObjects: a property write or a call copies them), in
# place of a make_struct per write (14 a frame, 2026-10-11 perf). Each is consumed before it is filled again.
_scratch = {}


def _tvec(x, y, z):
    v = _scratch.get("v")
    if v is None:
        v = _scratch["v"] = _vec(0.0, 0.0, 0.0)
    v.X, v.Y, v.Z = x, y, z
    return v


def _trot(p, y, r=0):
    o = _scratch.get("r")
    if o is None:
        o = _scratch["r"] = _rot(0, 0)
    o.Pitch, o.Yaw, o.Roll = int(p), int(y), int(r)
    return o


# ---------------------------------------------------------------- sound
# his sound events' packages: looked up by path first (rooting.py keeps them; unrooted, the engine dropped them and
# every miss ran a find_all: Overcharge's nova and Energize's zap were silent, 2026-10-09)
SOUND_PACKAGES = ("WilhelmCopy_Ake_Cork_FX_Player_Enforcer", "WilhelmCopy_Ake_Mon_Probe")


def _play(actor, leaf: str) -> None:
    path = _state["sounds"].get(leaf)
    ev = _find("AkEvent", path) if path else None
    for pkg in SOUND_PACKAGES if ev is None else ():
        ev = _find("AkEvent", f"{pkg}.{leaf}")
        if ev is not None:
            _state["sounds"][leaf] = ev._path_name()
            break
    if ev is None and leaf not in _state.setdefault("sound_scanned", set()):
        _state["sound_scanned"].add(leaf)               # one scan per sound per session, never one per play
        for e in unrealsdk.find_all("AkEvent"):
            if e.Name == leaf:
                ev = e
                _state["sounds"][leaf] = e._path_name()
                break
    if ev is None:
        _log_once("nosound:" + leaf, f"{leaf} not resident: no sound")
        return
    from . import audio
    audio.bind_once("saint sound")
    got = actor.PlayAkEvent(InSoundCue=ev, bNotReplicated=True)
    _log_once("sound:" + leaf, f"{leaf} -> {got}")


# ---------------------------------------------------------------- body particles
def _axes(p, y, r):
    """UE3 FRotationMatrix axes of a rotator (units)."""
    p, y, r = p * TO_RAD, y * TO_RAD, r * TO_RAD
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    return ((cp * cy, cp * sy, sp),
            (sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, -sr * cp),
            (-(cr * sp * cy + sr * sy), cy * sr - cr * sp * sy, cr * cp))


def _in_basis(v, axes):
    return tuple(v[0] * axes[0][k] + v[1] * axes[1][k] + v[2] * axes[2][k] for k in range(3))


def _rotator(axes):
    """FMatrix::Rotator."""
    X, Y, Z = axes
    pitch = math.atan2(X[2], math.hypot(X[0], X[1]))
    yaw = math.atan2(X[1], X[0])
    sy = (-math.sin(yaw), math.cos(yaw), 0.0)          # _axes(pitch, yaw, 0)[1] (roll 0), without the other axes
    roll = math.atan2(_dot(Z, sy), _dot(Y, sy))
    return int(pitch / TO_RAD), int(yaw / TO_RAD), int(roll / TO_RAD)


def _socket(comp, name):
    if not _out:
        _out.update(loc=_vec(0.0, 0.0, 0.0), rot=_rot(0, 0))
    r = comp.GetSocketWorldLocationAndRotation(InSocketName=name, OutLocation=_out["loc"], OutRotation=_out["rot"])
    if not isinstance(r, tuple) or not r[0]:
        return None
    if len(r) == 3:             # (return value, OutLocation, OutRotation): out params in order (pyunrealsdk)
        loc, rot = r[1], r[2]
    else:                       # the old scan; every failed hasattr on a struct raised inside the SDK (2026-10-11 perf)
        loc = next(v for v in r if hasattr(v, "X"))
        rot = next(v for v in r if hasattr(v, "Pitch"))
    return (loc.X, loc.Y, loc.Z), (int(rot.Pitch), int(rot.Yaw), int(rot.Roll))


# per body particle, worked out once at import (they were per frame, 2026-10-11 audit): its socket offset in Saint's
# scaled mesh space and its relative rotation's axes
_FX_OFFSETS = tuple(tuple(c * SAINT_SCALE for c in fx[2]) for fx in BODY_FX)
_FX_REL_AXES = tuple(_axes(*fx[3]) for fx in BODY_FX)
_fx_memo = {}               # body particle k -> (socket rotation, its offset in world axes, its rotation): pure math
_out = {}                   # the out-parameter structs of GetSocketWorldLocationAndRotation, made once (plain data)
FX_TEMPLATE_CHECK = 0.25    # how often a remembered pool emitter's template is re-read (the pool recycles them)


def _place_fx(actor, comp_of, shift=(0.0, 0.0, 0.0), mesh=None) -> None:
    """Every body particle onto its socket (missing socket: the actor's origin and rotation), plus `shift`: the move
    the engine still makes this frame (his Velocity), so they don't trail him by a frame. Sent every frame, as before
    the 2026-10-11 perf passes: skipping 'unchanged' moves and checking the template 4 times a second lost both
    Saint's and Wolf's thrusters (user, 2026-10-12)."""
    if mesh is None:
        mesh = _mesh(actor)
    for k, (_t, sock, off, rel, _s, _c) in enumerate(BODY_FX):
        comp = comp_of(k)
        if comp is None:
            continue
        at = _socket(mesh, sock)
        if at is None:
            _log_once("nosock:" + sock, f"Saint's mesh has no socket {sock}: that particle sits at his origin")
            L, R = actor.Location, actor.Rotation
            at = ((L.X, L.Y, L.Z), (int(R.Pitch), int(R.Yaw), int(R.Roll)))
        (lx, ly, lz), srot = at
        sa = _axes(*srot)
        d = _in_basis(_mul(off, SAINT_SCALE), sa)
        world = tuple(_in_basis(a, sa) for a in _axes(*rel))
        comp.SetTranslation(_vec(lx + d[0] + shift[0], ly + d[1] + shift[1], lz + d[2] + shift[2]))
        comp.SetRotation(_rot(*_rotator(world)))


def _fx_comp(k):
    """A body particle's pool emitter by its path, its template checked every call: the pool recycles finished
    emitters (Wolf's jets share the template name), so never move or stop someone else's."""
    paths = _state.get("fx") or []
    if k >= len(paths) or paths[k] is None:
        return None
    comp = _find("ParticleSystemComponent", paths[k])
    if comp is not None and k < len(BODY_FX) and not _pool_comp_is(comp, BODY_FX[k][0]):
        paths[k] = None                 # finished and handed out again: never move or stop someone else's emitter
        return None
    return comp


def _start_fx(actor) -> None:
    pool = actor.WorldInfo.MyEmitterPool
    paths = []
    for template, sock, _o, _r, scale, color in BODY_FX:
        ps = _find("ParticleSystem", template)
        if ps is None:
            _log_once("nofx:" + template, f"{template} not resident: Saint's {sock} particle missing")
            paths.append(None)
            continue
        try:
            comp = pool.SpawnEmitter(EmitterTemplate=ps, SpawnLocation=actor.Location, SpawnRotation=actor.Rotation)
            if pool_render_reset(comp):         # a recycled emitter another user left owner-only / foreground
                _log_once("fxreset:" + sock, f"Saint's {sock} particle came from the pool with another user's "
                                             "render flags: reset")
            if comp.HiddenGame:
                comp.SetHidden(False)           # likewise a hidden one: the pool keeps that flag too
            comp.SetScale(scale * SAINT_SCALE)
            if color is not None:
                comp.SetVectorParameter(ParameterName="Color", Param=_vec(*color))
            paths.append(comp._path_name())
        except Exception:  # noqa: BLE001
            _log_once("fxfail:" + sock, f"Saint's {sock} particle failed: " + traceback.format_exc().splitlines()[-1])
            paths.append(None)
    _state["fx"] = paths
    _state["fx_sent"] = {}                      # a recycled emitter can come back on a path we remember
    try:
        _place_fx(actor, _fx_comp)
    except Exception:  # noqa: BLE001
        _log_once("fxplace", "placing Saint's particles failed: " + traceback.format_exc().splitlines()[-1])
    _log(f"body particles: {sum(p is not None for p in paths)}/{len(paths)}")


def _eye(actor, shift):
    """His "Eye": the bone (TPS's SourceSocket names it; the SkelControl list names the bone), else the FX_Eye socket,
    else his origin; moved by `shift` like the body particles."""
    mesh = _mesh(actor)
    p = None
    try:
        v = mesh.GetBoneLocation(BEAM_FROM, 0)
        if v is not None and (v.X or v.Y or v.Z):
            p = (v.X, v.Y, v.Z)
    except Exception:  # noqa: BLE001
        p = None
    if p is None:
        at = _socket(mesh, "FX_Eye")
        p = at[0] if at is not None else (actor.Location.X, actor.Location.Y, actor.Location.Z)
        _log_once("beam-eye", f"no {BEAM_FROM} bone on Saint: the beam starts at {'FX_Eye' if at else 'his origin'}")
    return (p[0] + shift[0], p[1] + shift[1], p[2] + shift[2])


def _beam_target(pawn):
    at = None
    try:
        at = _socket(pawn.Mesh, BEAM_TO)
    except Exception:  # noqa: BLE001
        at = None
    if at is not None:
        return at[0]
    _log_once("beam-to", f"no {BEAM_TO} socket on Wilhelm: the beam ends at his centre")
    L = pawn.Location
    return (L.X, L.Y, L.Z)


# no beam on summon: the "few seconds" seen in TPS were a hurt Wilhelm being healed (user, 2026-10-09)
BEAM_INTRO = 0.0


def _wants_beam(pawn) -> bool:
    """TPS's two constraints: alive and not in FFYL, below full health; and the first seconds after he appears."""
    if not _state.get("skill_on"):
        return False
    if time.monotonic() < _state.get("beam_intro_until", 0.0):
        return True
    try:
        injured = bool(pawn.IsInjured())
    except Exception:  # noqa: BLE001
        injured = False
        _log_once("beam-injured", "IsInjured() unreadable: the beam ignores FFYL")
    try:
        # a full pool can read a whole number against a fractional max (1915 of 1915.7): within 1 point is full (the
        # beam stayed on at full health with a 0.5 margin, 2026-10-07)
        health, top = float(pawn.GetHealth()), float(pawn.GetMaxHealth())
        want = not injured and health > 0 and health < top - 1.0
        if want != _state.get("beam_want"):
            _state["beam_want"] = want
            character.detail(f"saint: heal beam {'wanted' if want else 'not wanted'}: health {health:g} of {top:g}, "
                             f"injured {injured}")
        return want
    except Exception:  # noqa: BLE001
        return False


def _beam_comp():
    path = _state.get("beam")
    return _find("ParticleSystemComponent", path) if path else None


# The beam is TPS's own: Skill_SupportDroneHealthRegen's Behavior_FireBeam (bLockTarget, Eye -> SnapZoom - 75 u,
# FireMode_ProbeShared_Shield: LBL_Always, Speed 500), which BL2 runs as script on any ILightProjectileManagerOwner,
# and Saint is a WillowAIPawn. The hand-placed particle looked like a cone, TPS's beam bends as it follows (user,
# 2026-10-09). Fired once when wanted, Behavior_DestroyBeams when not.
FIRE_MODE = ("FiringModeDefinition", "GD_ProbeShared.FiringModes.FireMode_ProbeShared_Shield")
HEAL_DAMAGE_TYPE = ("WillowDamageTypeDefinition", "GD_Healing.DamageType.DmgType_Healing_Impact_NoDoT")
BEAM_TARGET_OFFSET = (0.0, 0.0, -75.0)


def _apply_on(beh, actor, instigator) -> None:
    beh.ApplyBehaviorToContext(ContextObject=actor, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                               SelfObject=actor, MyInstigatorObject=instigator, OtherEventParticipantObject=None,
                               EventData=unrealsdk.make_struct("BehaviorParameters"))


# The strobe where the beam meets Wilhelm (user, 2026-10-13, photosensitivity): Part_Drone_ShieldBeam's five "Impact"
# layer emitters, placed on the beam ('Core') by LocationEmitter: 'Glow' (Mat_SirenGlowMOD, 500-800 u sprites, 10 a
# second, 0.12 s life, colour x3: a screen-sized 10 Hz flash in first person, the beam ends 75 u under his eyes),
# 'Main_Sparks' (15 a second, 0.1-0.2 s, colour x3), 'Dummy' (1 a second, fires the spawn events) and the event-spawned
# 'Sparks' and second 'Glow'. Their LOD levels are switched off on the very template the firing mode draws (our copy,
# reached through the mode, not by path: BL2's Surveyors have the same path in their maps). The beam ('Core'), its
# jet glow, rings and dust stay.
BEAM_STROBE_EMITTERS = {"Glow", "Main_Sparks", "Sparks", "Dummy"}


def _calm_beam_fx(mode) -> None:
    ps = mode.PartSysTemplate
    if ps is None:
        return
    off = []
    for em in ps.Emitters:
        try:
            if em is None or str(em.EmitterName) not in BEAM_STROBE_EMITTERS:
                continue
            for lod in em.LODLevels:
                if lod is not None and lod.bEnabled:
                    lod.bEnabled = False
                    off.append(str(em.EmitterName))
        except Exception:  # noqa: BLE001
            _log_once("beam-calm", "beam impact flash not switched off: " + traceback.format_exc().splitlines()[-1])
    if off:
        _log(f"heal beam: impact flash emitters off on {ps.Name} ({len(off)} LOD levels: {sorted(set(off))})")


def _fire_beam(actor, pawn) -> bool:
    mode = _find(*FIRE_MODE)
    if mode is None:
        _log_once("no-firemode", f"{FIRE_MODE[1]} not resident: no heal beam")
        return False
    _calm_beam_fx(mode)
    beh =unrealsdk.construct_object("Behavior_FireBeam", actor, "WilhelmSaintBeam", 0, None)
    beh.FiringModeDefinition = mode
    beh.bLockTarget = True
    beh.SourceSocket = BEAM_FROM
    beh.TargetSocket = BEAM_TO
    beh.TargetOffset = _vec(*BEAM_TARGET_OFFSET)
    beh.NumBeams = 1
    dt = _find(*HEAL_DAMAGE_TYPE)
    if dt is not None:
        beh.DamageTypeDefinition = dt
    ctx = beh.TargetContext
    ctx.BehaviorContext = unrealsdk.find_enum("EBehaviorContext").BCONTEXT_MyInstigator
    beh.TargetContext = ctx
    _apply_on(beh, actor, pawn)
    return True


def _destroy_beams(actor) -> None:
    beh = unrealsdk.construct_object("Behavior_DestroyBeams", actor, "WilhelmSaintBeamOff", 0, None)
    beh.bDestroyAllBeams = True
    _apply_on(beh, actor, actor)


BEAM_CHECK = 0.1               # health / FFYL re-read 10 times a second (three native calls a frame before)
# health hovering at the full line (regen against chip damage) could switch the beam on and off at the 10 Hz check,
# each start a fresh beam: the beam keeps a state at least this long (skill end / FFYL / death still end it at once)
BEAM_MIN_HOLD = 1.0


def _beam(actor, pawn, shift, lead=(0.0, 0.0, 0.0)) -> None:
    """TPS's FireBeam on / off, every frame (cheap when nothing changes)."""
    now = time.monotonic()
    if now >= _state.get("beam_check", 0.0) or not _state.get("skill_on"):
        _state["beam_check"] = now + BEAM_CHECK
        _state["beam_w"] = _wants_beam(pawn)
    want = _state.get("beam_w", False)
    on = _state.get("fb_on")
    if bool(want) != bool(on) and _state.get("skill_on") and now < _state.get("fb_since", 0.0) + BEAM_MIN_HOLD:
        try:
            urgent = not want and (bool(pawn.IsInjured()) or float(pawn.GetHealth()) <= 0)
        except Exception:  # noqa: BLE001
            urgent = True
        if not urgent:
            return
    if want and not on:
        if _fire_beam(actor, pawn):
            _state["fb_on"] = actor._path_name()
            _state["fb_since"] = now
            _log_once("fb-on", "heal beam: TPS's FireBeam on Saint")
    elif not want and on:
        _state["fb_since"] = now
        try:
            _destroy_beams(actor)
        except Exception:  # noqa: BLE001
            _log_once("fb-off-fail", "heal beam off failed: " + traceback.format_exc().splitlines()[-1])
        _state["fb_on"] = None
    return


def _old_beam(actor, pawn, shift, lead=(0.0, 0.0, 0.0)) -> None:
    """The hand-placed particle beam (before 2026-10-09's FireBeam), kept for comparison."""
    comp = _beam_comp()
    if not _wants_beam(pawn):
        if comp is not None:
            _beam_off()
        return
    start, end = _eye(actor, shift), _beam_target(pawn)
    end = (end[0] + lead[0], end[1] + lead[1], end[2] + lead[2])
    sv, ev = _vec(*start), _vec(*end)
    if comp is None:
        ps = _find(*BEAM_FX)
        if ps is None:
            _log_once("no-beam", f"{BEAM_FX[1]} not resident: no heal beam")
            return
        comp = actor.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=ps, SpawnLocation=sv,
                                                          SpawnRotation=_rot(0, 0))
        if comp is None:
            _log_once("beam-spawn", "the heal beam did not spawn")
            return
        idx = []
        for k, em in enumerate(ps.Emitters):
            try:
                td = em.LODLevels[0].TypeDataModule if em is not None and len(em.LODLevels) else None
                if td is not None and "Beam" in td.Class.Name:
                    idx.append(k)
            except Exception:  # noqa: BLE001
                continue
        _state.update(beam=comp._path_name(), beam_emitters=idx)
        _log(f"heal beam on ({len(idx)} beam emitters of {len(ps.Emitters)})")
    d = _norm(_sub(end, start))
    dv = _vec(*d)
    comp.SetTranslation(sv)
    for k in _state.get("beam_emitters") or ():
        comp.SetBeamSourcePoint(EmitterIndex=k, NewSourcePoint=sv, SourceIndex=0)
        comp.SetBeamTargetPoint(EmitterIndex=k, NewTargetPoint=ev, TargetIndex=0)
        comp.SetBeamEndPoint(EmitterIndex=k, NewEndPoint=ev)
    for name, value in (("SourceLocation", sv), ("TargetLocation", ev), ("SourceTangent", dv), ("TargetTangent", dv),
                        ("Direction", dv)):
        comp.SetVectorParameter(ParameterName=name, Param=value)


def _beam_off() -> None:
    on = _state.get("fb_on")
    _state["fb_on"] = None
    if on:
        a = _find("WillowAIPawn", on)
        if a is not None and not a.bDeleteMe:
            try:
                _destroy_beams(a)
            except Exception:  # noqa: BLE001
                pass
    comp = _beam_comp()
    if comp is not None:
        try:
            comp.DeactivateSystem()
        except Exception:  # noqa: BLE001
            pass
        _log("heal beam off")
    _state.update(beam=None, beam_emitters=None)


SDPG_WORLD = 1                  # ESceneDepthPriorityGroup: a primitive's default, the pool's emitters' own
POOL_FLAGS = ("bOnlyOwnerSee", "bOwnerNoSee", "bInWorldForeground")


def pool_render_reset(comp, depth: bool = True) -> bool:
    """A pool emitter back to the pool's own render flags; True when something had to change. The pool hands its
    components out again with whatever flags their last user set and never resets them: the Vengeance Cannon's
    first-person flash (bOnlyOwnerSee, bInWorldForeground, the arms' foreground depth group, cybercommando._vc_flash)
    left them on every emitter it used, and whatever drew with one of those afterwards (Saint's jets, pool emitters
    like every body particle here; Wolf's) showed only to its owner, i.e. to no one (2026-10-12). depth=False leaves
    the depth group alone (Wolf's mesh is foreground in TPS's archetype: his own attachments may be too)."""
    changed = False
    for f in POOL_FLAGS:
        if bool(getattr(comp, f)):
            setattr(comp, f, False)
            changed = True
    if depth and int(comp.DepthPriorityGroup) != SDPG_WORLD:
        comp.SetDepthPriorityGroup(SDPG_WORLD)
        changed = True
    if changed:
        hidden = bool(comp.HiddenGame)
        comp.SetHidden(True)                    # the render state picks the flags up (as cybercommando's flash does)
        comp.SetHidden(hidden)
    return changed


def _safe_read(fn, default="?"):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return default


def _psc_line(comp, templates: dict) -> str:
    """`enforcer jets`: one particle component's state, and once per template its emitters (LOD 0 on/off, material)."""
    t = _safe_read(lambda: comp.Template, None)
    tname = _safe_read(lambda: t.Name, None) if t is not None else None
    line = (f"{_safe_read(lambda: comp.Name)} (outer {_safe_read(lambda: comp.Outer.Name)}, owner "
            f"{_safe_read(lambda: comp.Owner.Name if comp.Owner is not None else None)}): template {tname}, "
            f"hidden {_safe_read(lambda: bool(comp.HiddenGame))}, active {_safe_read(lambda: bool(comp.bIsActive))}, "
            f"attached {_safe_read(lambda: bool(comp.bAttached))}, onlyOwnerSee {_safe_read(lambda: bool(comp.bOnlyOwnerSee))}, "
            f"ownerNoSee {_safe_read(lambda: bool(comp.bOwnerNoSee))}, foreground "
            f"{_safe_read(lambda: bool(comp.bInWorldForeground))}, dpg {_safe_read(lambda: int(comp.DepthPriorityGroup))}, "
            f"scale {_safe_read(lambda: round(float(comp.Scale), 3))}")
    if t is not None and tname not in templates:
        ems = []
        for em in _safe_read(lambda: list(t.Emitters), []):
            lod = _safe_read(lambda e=em: e.LODLevels[0] if e is not None and len(e.LODLevels) else None, None)
            mat = _safe_read(lambda l=lod: l.RequiredModule.Material._path_name()
                             if l is not None and l.RequiredModule is not None and l.RequiredModule.Material is not None
                             else None, None)
            ems.append(f"{_safe_read(lambda e=em: str(e.EmitterName))} "
                       f"{'on' if _safe_read(lambda l=lod: bool(l.bEnabled), False) else 'OFF'} {mat}")
        templates[tname] = f"  template {_safe_read(lambda: t._path_name())}: " + "; ".join(ems)
    return line


def jets(pc, fix: bool = False) -> list:
    """`enforcer jets [fix]`: every particle component on Wolf (his mesh's attachments and components), on Saint (his
    mesh's, hidden on purpose, and his body particles), Wolf's archetype's own (the BodyClass's templates, which a
    shared-component bug would show hidden or off) and the emitter pool's (how many carry another user's owner-only /
    foreground flags). `fix` resets those flags on Wolf's, Saint's body particles and the pool's emitters."""
    out, templates, fixed = [], {}, 0
    for w in wolf.wolves_in(pc.WorldInfo):
        comps = [a.Component for a in _safe_read(lambda: list(w.Mesh.Attachments), [])]
        comps += [c for c in _safe_read(lambda: list(w.Components), []) if c not in comps]
        comps = [c for c in comps if c is not None and _safe_read(lambda c=c: c.Class.Name) == "ParticleSystemComponent"]
        out.append(f"Wolf {w.Name}: {len(comps)} particle components")
        for c in comps:
            if fix and _safe_read(lambda c=c: pool_render_reset(c, depth=False), False):
                fixed += 1
            out.append("  " + _psc_line(c, templates))
    s = _current()
    if s is not None:
        att = [a.Component for a in _safe_read(lambda: list(_mesh(s).Attachments), [])]
        att = [c for c in att if c is not None and _safe_read(lambda c=c: c.Class.Name) == "ParticleSystemComponent"]
        out.append(f"Saint {s.Name}: {len(att)} mesh particles (Wolf's, hidden on purpose)")
        out += ["  " + _psc_line(c, templates) for c in att]
        for k, fx in enumerate(BODY_FX):
            comp = _fx_comp(k)
            if comp is None:
                out.append(f"  body particle {k} ({fx[0].rsplit('.', 1)[-1]} at {fx[1]}): not playing")
                continue
            if fix and _safe_read(lambda c=comp: pool_render_reset(c), False):
                fixed += 1
            out.append(f"  body particle {k} at {fx[1]}: " + _psc_line(comp, templates))
    else:
        out.append("no Saint out")
    arch = _find("WillowAIPawn", wolf.WOLF_ARCHETYPE)
    if arch is not None:
        for a in _safe_read(lambda: list(arch.BodyClass.BodyComposition.Attachments), []):
            c = _safe_read(lambda a=a: a.Data.ComponentData.Component, None)
            if c is not None and _safe_read(lambda c=c: c.Class.Name) == "ParticleSystemComponent":
                out.append("  archetype " + _psc_line(c, templates))
    pool = _safe_read(lambda: pc.WorldInfo.MyEmitterPool, None)
    if pool is not None:
        for field in ("PoolComponents", "ActiveComponents"):
            comps = _safe_read(lambda f=field: [c for c in getattr(pool, f) if c is not None], None)
            if comps is None:
                out.append(f"pool {field}: unreadable")
                continue
            bad = [c for c in comps if _safe_read(lambda c=c: any(bool(getattr(c, f)) for f in POOL_FLAGS), False)]
            if fix:
                fixed += sum(1 for c in bad if _safe_read(lambda c=c: pool_render_reset(c), False))
            out.append(f"pool {field}: {len(comps)}, {len(bad)} with owner-only / foreground flags "
                       f"({sorted({_safe_read(lambda c=c: c.Template.Name, None) for c in bad}, key=str)[:8]})")
    out += list(templates.values())
    if fix:
        out.append(f"fix: render flags reset on {fixed} component(s)")
    return out


def _pool_comp_is(comp, template_path: str) -> bool:
    """A pool emitter we remember by path is still ours only while it plays our template: a finished one goes back to
    the pool and is handed out again (Zero Hour's ring was switched off by Saint's exit, 2026-10-09)."""
    try:
        t = comp.Template
        return t is not None and t.Name == template_path.rsplit(".", 1)[-1]
    except Exception:  # noqa: BLE001
        return False


def _stop_fx() -> None:
    for k in range(len(_state.get("fx") or [])):
        comp = _fx_comp(k)
        if comp is not None and k < len(BODY_FX) and _pool_comp_is(comp, BODY_FX[k][0]):
            try:
                comp.DeactivateSystem()
            except Exception:  # noqa: BLE001
                pass
    _state["fx"] = None


# ---------------------------------------------------------------- spawn / destroy
def _drive(actor, vel, is_pawn=None) -> None:
    """Moves him by vel (units/s) this tick: a mesh actor in PHYS_Projectile, a pawn in PHYS_Flying. is_pawn: "he has
    a Mesh", when the caller has read it already (frame, once a frame)."""
    if is_pawn is None:
        is_pawn = getattr(actor, "Mesh", None) is not None
    if not is_pawn:
        actor.Physics = PHYS_PROJECTILE
        actor.Velocity = _tvec(*vel)
        return
    actor.Physics = PHYS_FLYING
    if actor.AirSpeed < PAWN_AIR_SPEED:
        actor.AirSpeedBaseValue = PAWN_AIR_SPEED
        actor.AirSpeed = PAWN_AIR_SPEED
    n = _len(vel)
    actor.Velocity = _tvec(*vel)
    actor.Acceleration = _tvec(*(_mul(vel, 1.0 / n) if n > 1e-3 else (0.0, 0.0, 0.0)))


SAINT_MATERIAL = ("MaterialInstanceConstant", "Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_SupportDrone")


def _materials(menu) -> list:
    """His own ethereal material (TPS's Mati_Wilhelm_SupportDrone on Master_CreatureEthereal, shaders in his package's
    cache: tools/wilhelm_shaders.py), which his digistruct-in drives; the menu Saint's stand-in (on BL2's Master_Player)
    only when it is missing."""
    own = _find(*SAINT_MATERIAL)
    if own is not None:
        return [own] * max(1, len(menu.Materials))
    _log_once("no-mat", f"{SAINT_MATERIAL[1]} not resident: Saint wears the menu stand-in")
    return list(menu.Materials)


def _saint_class(template):
    """An AIClassDefinition like Wolf's named "Saint", built once per session in Transient and rooted (found again
    before building: construct_object over an existing object reinitialises it)."""
    ai = _find("AIClassDefinition", f"Transient.{SAINT_AICLASS}")
    if ai is None:
        ai = unrealsdk.construct_object("AIClassDefinition", unrealsdk.find_object("Package", "Transient"),
                                        SAINT_AICLASS, 0, template)
        ai.ObjectFlags = int(ai.ObjectFlags) | RF_ROOTSET
    ai.DefaultDisplayName = SAINT_NAME
    return ai


def _hide_wolf_parts(actor) -> int:
    """Wolf's archetype brings his own particle components (jets, scanner): off, Saint has his own (BODY_FX)."""
    n = 0
    for comp in list(actor.Components):
        try:
            if comp is not None and comp.Class.Name == "ParticleSystemComponent":
                comp.DeactivateSystem()
                comp.SetHidden(True)
                n += 1
        except Exception:  # noqa: BLE001
            continue
    return n


def _spawn_pawn(pawn, loc, rot, menu, tree):
    arch = _find("WillowAIPawn", wolf.WOLF_ARCHETYPE)
    if arch is None:
        _log_once("no-arch", f"{wolf.WOLF_ARCHETYPE} not resident: Saint falls back to a mesh actor")
        return None
    actor = pawn.Spawn(arch.Class, pawn, SAINT_TAG, loc, rot, arch, True)
    if actor is None:
        return None
    notes = []
    comp = actor.Mesh
    comp.SetSkeletalMesh(menu.SkeletalMesh)
    comp.AnimSets = list(menu.AnimSets)
    if tree is not None:
        comp.SetAnimTreeTemplate(tree)
    for k, mat in enumerate(_materials(menu)):
        if mat is not None:
            comp.SetMaterial(k, mat)
    comp.SetTranslation(_vec(0.0, 0.0, 0.0))
    comp.SetRotation(_rot(0, 0))
    comp.SetScale(1.0)
    actor.SetDrawScale(SAINT_SCALE)
    notes.append(f"{_hide_wolf_parts(actor)} Wolf particles off")
    # flies through everything (TPS: COLLIDE_NoCollision); still an actor the crosshair targeting sees
    for field, value in (("bBlockActors", False), ("bCollideWorld", False), ("bProjTarget", False),
                         ("bPathColliding", False)):
        try:
            setattr(actor, field, value)
        except Exception:  # noqa: BLE001
            pass
    pc = pawn.Controller
    steps = (
        ("AIClass", lambda: setattr(actor, "AIClass", _saint_class(arch.AIClass))),
        ("master", lambda: setattr(actor, "PlayerMasterPRI", pc.PlayerReplicationInfo)),
        ("allegiance", lambda: setattr(actor, "Allegiance", pawn.Allegiance)),
        # BL2's pet level (Deathtrap's rule, which Wolf's factory runs natively): his level + OP at the level cap
        ("level", lambda: (actor.SetExpLevel(oplevel.pet_level(pawn)), actor.SetGameStage(oplevel.pet_level(pawn)))),
        ("health", lambda: (actor.SetMaxHealth(SAINT_HEALTH), actor.SetHealth(SAINT_HEALTH))),
        ("no shield", lambda: actor.DestroyShieldArmor()),           # Wolf's; TPS's Saint has none (R7.2)
        # his own voice: Wolf's archetype brings Wolf's name tag (PersonalAssistant); Saint's lines answer to
        # PersonalAssistant2 in the same dialog group
        ("voice", lambda: actor.SetDialogNameTag(_find("WillowDialogNameTag", SAINT_NAME_TAG))),
    )
    for label, fn in steps:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            notes.append(f"{label} failed ({e})")
    try:
        notes.append(f"health {round(actor.GetHealth())}/{round(actor.GetMaxHealth())}, shield "
                     f"{round(actor.GetMaxShieldStrength())}, level {actor.GetExpLevel()}, physics {int(actor.Physics)}")
    except Exception as e:  # noqa: BLE001
        notes.append(f"readback failed ({e})")
    _log(f"pawn Saint: {'; '.join(notes)}")
    return actor


def _digistruct_in(actor) -> None:
    effect = _find(*DIGI_IN)
    if effect is None:
        _log_once("no-digi", f"{DIGI_IN[1]} not resident: no digistruct-in")
        return
    try:
        beh = unrealsdk.construct_object("Behavior_CoordinatedEffect", actor, "WilhelmSaintDigiIn", 0, None)
        beh.Effect = effect
        beh.Status = unrealsdk.find_enum("EChangeStatus").CHANGE_Enable
        beh.ApplyBehaviorToContext(ContextObject=actor, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                                   SelfObject=actor, MyInstigatorObject=actor, OtherEventParticipantObject=None,
                                   EventData=unrealsdk.make_struct("BehaviorParameters"))
        _log_once("digi", "digistruct-in on Saint")
    except Exception:  # noqa: BLE001
        _log_once("digi-fail", "Saint's digistruct-in failed: " + traceback.format_exc().splitlines()[-1])


def _spawn(pawn, at=None) -> None:
    menu = _find(*MENU_SAINT)
    # the menu Saint's tree is the one the build set (GD_SupportDrone is renamed under WilhelmCopy_ in the package)
    tree = (menu.AnimTreeTemplate if menu is not None else None) or _find(*SAINT_TREE)
    if menu is None or menu.SkeletalMesh is None:
        _log_once("no-menu", f"{MENU_SAINT[1]} not resident: no Saint")
        return
    L = pawn.Location
    yaw = int(pawn.Rotation.Yaw)
    o = _rotz(TO_FOLLOW[0], yaw)
    loc = _vec(L.X + o[0], L.Y + o[1], L.Z + o[2]) if at is None else _vec(*at)
    if AS_PAWN:
        try:
            actor = _spawn_pawn(pawn, loc, _rot(0, yaw + 32768), menu, tree)
        except Exception:  # noqa: BLE001
            actor = None
            _log("pawn Saint failed: " + traceback.format_exc().splitlines()[-1])
        if actor is not None:
            _drive(actor, (0.0, 0.0, 0.0))
            _state.update(actor=actor.Name, owner=pawn.Name, m=None)
            _remember(actor)
            _state["hold_until"] = time.monotonic() + SUMMON_HOLD
            _state["beam_intro_until"] = time.monotonic() + BEAM_INTRO
            try:
                _hide_scanner(actor)
            except Exception:  # noqa: BLE001
                pass
            _digistruct_in(actor)
            from . import dreadnought
            dreadnought.on_saint(pawn.Controller)
            _log(f"spawned {actor.Name} (pawn)")
            _start_fx(actor)
            _play(actor, SOUND_IN)
            return
    cls = unrealsdk.find_class("SkeletalMeshActorSpawnable")
    actor = pawn.Spawn(cls, pawn, SAINT_TAG, loc, _rot(0, yaw + 32768), None, True)
    if actor is None:
        _state["spawn_failed"] += 1
        _log(f"spawn failed (#{_state['spawn_failed']})")
        return
    comp = actor.SkeletalMeshComponent
    comp.SetSkeletalMesh(menu.SkeletalMesh)
    comp.AnimSets = list(menu.AnimSets)
    if tree is not None:
        comp.SetAnimTreeTemplate(tree)
    for k, mat in enumerate(_materials(menu)):
        if mat is not None:
            comp.SetMaterial(k, mat)
    actor.SetDrawScale(SAINT_SCALE)
    for field, value in (("bCollideActors", False), ("bBlockActors", False), ("bCollideWorld", False),
                         ("bProjTarget", False)):
        try:
            setattr(actor, field, value)
        except Exception:  # noqa: BLE001
            pass
    try:
        comp.SetActorCollision(False, False)
    except Exception:  # noqa: BLE001
        pass
    actor.Physics = PHYS_PROJECTILE
    actor.Velocity = _vec(0.0, 0.0, 0.0)
    _state["actor"] = actor.Name
    _state["owner"] = pawn.Name
    _state["m"] = None
    _log(f"spawned {actor.Name} ({_state['actor']}): mesh {menu.SkeletalMesh.Name}, tree "
         f"{tree.Name if tree is not None else None}, scale {SAINT_SCALE}")
    _start_fx(actor)
    _play(actor, SOUND_IN)


def _kill(actor) -> str:
    """Hidden at once, then destroyed: Behavior_Destroy (script wrapper of the native Destroy), else a LifeSpan the
    engine counts down; returns what it saw."""
    notes = []
    try:
        actor.bHideInfoOnHud = True                    # a pawn's target panel (Digi-Jack: nameplates outlived Destroy)
        actor.PlayerMasterPRI = None
    except Exception:  # noqa: BLE001
        pass
    for label, fn in (("hidden", lambda: actor.SetHidden(True)),
                      ("velocity 0", lambda: setattr(actor, "Velocity", _vec(0.0, 0.0, 0.0))),
                      ("Behavior_Destroy", lambda: actor.Behavior_Destroy())):
        try:
            fn()
            notes.append(label)
        except Exception as e:  # noqa: BLE001
            notes.append(f"{label} failed ({e})")
    try:
        if not actor.bDeleteMe:
            actor.LifeSpan = 0.01
            notes.append("LifeSpan 0.01 (not deleted yet)")
        else:
            notes.append("bDeleteMe")
    except Exception as e:  # noqa: BLE001
        notes.append(f"check failed ({e})")
    return ", ".join(notes)


def _exit_fx(actor) -> None:
    ps = _find(*EXIT_FX)
    if ps is None:
        _log_once("no-exit-fx", f"{EXIT_FX[1]} not resident: no digistruct on exit")
        return
    try:
        comp = actor.WorldInfo.MyEmitterPool.SpawnEmitter(EmitterTemplate=ps, SpawnLocation=actor.Location,
                                                           SpawnRotation=actor.Rotation)
        if comp is not None:
            comp.SetScale(EXIT_FX_SCALE)
    except Exception:  # noqa: BLE001
        _log_once("exit-fx-fail", "exit digistruct failed: " + traceback.format_exc().splitlines()[-1])


def _known_saints() -> list:
    """Saint by his remembered path (one lookup); the full scan (_saints: find_all twice) only when one was spawned
    and the path misses (2026-10-11 audit: the skill's end scanned twice, once here and once in _destroy)."""
    s = _current()
    if s is not None:
        return [s]
    if _state.get("actor") or _state.get("path"):
        return _saints()
    return []


def _destroy(why: str, saints=None) -> None:
    saints = _known_saints() if saints is None else saints
    _stop_fx()
    _beam_off()
    _state.update(actor=None, m=None, path=None)
    for k, actor in enumerate(saints):
        if k == 0:
            try:
                _exit_fx(actor)
                _play(actor, SOUND_OUT)
            except Exception:  # noqa: BLE001
                pass
        _log(f"destroyed {actor.Name} ({why}): {_kill(actor)}")


# his two special moves (TPS: AnimTree_SupportDrone's SpecialMoveBlend; tps_re_saint.md R10.1), rooted (rooting.py:
# only Python names them, so the engine dropped them: "not resident", 2026-10-09). Their graphs are emptied: played
# from here their OnServerStop never fired (Zero Hour's explosion / zone / Destroy, 2026-10-09), so dreadnought.py does
# that part at the anim's end; Overcharge's only says his line (voice.py does)
MOVES = {"Overcharge": "GD_SupportDrone.Anims.Anim_Overcharge", "ZeroHour": "GD_SupportDrone.Anims.Anim_ZeroHour"}
MOVE_SECONDS = 1.4667                   # both anims (tps_re_skills.md 2.5 / 2.6)


def play_move(actor, which: str, keep_graph: bool = False) -> float:
    """One of his special moves on Saint through his SMComponent (the Jack mod's route); its length, or 0."""
    if actor is None:
        return 0.0
    leaf = MOVES[which]
    sm = _find("WillowAnimDefinition", "WilhelmCopy_" + leaf) or _find("WillowAnimDefinition", leaf)
    if sm is None:
        _log_once("nomove:" + which, f"{leaf} not resident: Saint has no {which} anim")
        return 0.0
    try:
        if not keep_graph:
            sm.BehaviorProviderDefinition = None
        comp = actor.SMComponent
        r = comp.Play(NewSMD=sm, PlayRateScale=1.0, Duration=0.0, CallbackName="None", CallbackObject=None, Data=None)
        seconds = float(r[0] if isinstance(r, tuple) else r or 0.0)
        _log_once("move:" + which, f"Saint plays {which} ({seconds:g} s)")
        return seconds if seconds > 0 else MOVE_SECONDS
    except Exception:  # noqa: BLE001
        _log_once("move-fail:" + which, f"Saint's {which} anim failed: " + traceback.format_exc().splitlines()[-1])
        return 0.0


def hold_for(seconds: float) -> None:
    """Keep Saint past the skill's end (Zero Hour: his anim first, then the blast; dreadnought.py removes him)."""
    _state["end_hold_until"] = time.monotonic() + seconds


def remove_now(why: str) -> None:
    _state["end_hold_until"] = 0.0
    saints = _known_saints()
    if saints:
        _destroy(why, saints)


def _pet_wolf(pc):
    from . import hunterkiller
    return hunterkiller._wolf(pc)


def get_pc_safe():
    from mods_base import get_pc
    return get_pc()


def his_pawn(pc):
    """Wilhelm's own pawn. On foot that is pc.Pawn; driving, in a passenger seat or on a turret pc.Pawn is the vehicle
    (or its seat pawn), and he is its Driver (BL2 also keeps him as the controller's MyWillowPawn). A vehicle with
    neither gives the vehicle back (as before), so a missing driver never retires Saint on its own.
    "If you despawn Wolf and Saint in a car, Saint permanently sticks around" (2026-10-13): the skill's end compared
    its owner (his pawn) with pc.Pawn (the car), _ours said no, skill_on stayed True and Saint was never retired."""
    try:
        p = pc.Pawn
    except Exception:  # noqa: BLE001
        return None
    if p is None:
        return None
    try:
        d = p.Driver                     # Vehicle only: a player pawn has no Driver
    except Exception:  # noqa: BLE001
        return p
    try:
        if d is not None and not d.bDeleteMe:
            return d
        m = pc.MyWillowPawn
        if m is not None and not m.bDeleteMe:
            return m
    except Exception:  # noqa: BLE001
        pass
    return p


def _ours(skill, ending: bool = False) -> bool:
    """The action skill actor belongs to the local Wilhelm (its pawn is ours, on foot or in a vehicle; at the end the
    pawn may already be cleared, then a running Saint skill counts)."""
    try:
        from mods_base import get_pc
        pc = get_pc()
        if pc is None or not character.is_wilhelm(pc) or "Deathtrap" not in skill.Class.Name:
            return False
        owner = getattr(skill, "MyWillowPlayerPawn", None) or getattr(skill, "Instigator", None)
        if owner is None:
            return ending and _state.get("skill_on", False)
        names = set()
        for p in (his_pawn(pc), pc.Pawn, getattr(pc, "MyWillowPawn", None)):
            if p is not None:
                names.add(p.Name)
        return owner.Name in names
    except Exception:  # noqa: BLE001
        return False


def _started(skill) -> None:
    """Saint lives with the action skill, as in TPS (his life is the skill's: spawned at its start, destroyed in
    ServerDestroySupportDrone at its end), not with Wolf's pawn, which outlived the skill (2026-10-07)."""
    if _ours(skill) and not _state.get("skill_on"):
        _state["skill_on"] = True
        _state["thrown_until"] = time.monotonic() + THROWN_WAIT
        apply_digi_scale()
        try:
            r = prepare_digi_out()
            if r != "already set":
                _log(r)
        except Exception:  # noqa: BLE001
            _log_once("digi-out-fail", "Wolf's digistruct-out failed: " + traceback.format_exc().splitlines()[-1])
        _log("action skill started")
        wolf.set_patrol_gate(True)                  # his patrol hooks before Wolf appears (the 1 s tick keeps it)
        from . import throw, dreadnought
        throw.schedule()
        dreadnought.on_cast(get_pc_safe())
        from . import hunterkiller, recall
        hunterkiller.on_cast(get_pc_safe())
        recall.on_cast(get_pc_safe())
        try:
            from . import voice
            voice.trigger(skill.MyWillowPlayerPawn or None, voice.ACTION_SKILL_LINE)
        except Exception:  # noqa: BLE001
            _log_once("askill-line", "his action-skill line failed: " + traceback.format_exc().splitlines()[-1])


def _ended(skill) -> None:
    """Only flagged here: destroying actors inside OnActionSkillEnded runs in the engine's teardown (the Jack mod's
    rule); the next PlayerTick removes him."""
    if _ours(skill, ending=True) and _state.get("skill_on"):
        _end_skill("action skill ended")


def _end_skill(why: str) -> None:
    """The skill is over (its end hook, or the tick finding it gone): the next 1 s tick retires Saint as on foot."""
    if _state.get("skill_on"):
        _state["skill_on"] = False
        _state["gone_ticks"] = 0
        _log(why)
        try:
            from . import recall
            recall.on_end(get_pc_safe())            # TPS's RetractDrones refund: on every end, recall or expiry
        except Exception:  # noqa: BLE001
            _log_once("recall-end", "recall refund failed: " + traceback.format_exc().splitlines()[-1])
        try:
            from . import dreadnought
            dreadnought.on_end(get_pc_safe())
            from . import hunterkiller
            hunterkiller.on_end(get_pc_safe())
        except Exception:  # noqa: BLE001
            _log_once("dn-end", "Zero Hour start failed: " + traceback.format_exc().splitlines()[-1])


# both the base and Deathtrap's own function: an override that skips super() fires only its own (2026-10-07); one
# function per hook, older mods_base can't stack decorators
@hook("WillowGame.ActionSkill:OnActionSkillStarted", Type.POST)
def _base_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _started(obj)


@hook("WillowGame.DeathtrapActionSkill:OnActionSkillStarted", Type.POST)
def _skill_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _started(obj)


@hook("WillowGame.ActionSkill:OnActionSkillEnded", Type.POST)
def _base_ended(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _ended(obj)


@hook("WillowGame.DeathtrapActionSkill:OnActionSkillEnded", Type.POST)
def _skill_ended(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _ended(obj)


@hook("WillowGame.WillowAIPawn:TakeDamage", Type.PRE)
def _no_damage(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """Saint takes no damage (TPS: bCanTakeDirectDamage / bCanTakeRadiusDamage unset, R7.1). Every AI pawn's damage
    comes through here: the stored actor name first, his mesh only on a match (2026-10-11 audit)."""
    name = _state["actor"]
    if not name or obj.Name != name:
        return None
    if is_saint(obj):
        return Block
    return None


def on_burst(obj) -> None:
    """His spawner projectile bursts (throw.py): Saint appears there, as TPS's IO did. From body's one
    WillowProjectile.Explode hook, the Definition already matched SAINT_SPAWNER."""
    try:
        if not _state.get("skill_on"):
            return
        from mods_base import get_pc
        pc = get_pc()
        pawn = his_pawn(pc) if pc is not None else None
        if pawn is None or obj.Instigator is None or obj.Instigator.Name != pawn.Name or _current() is not None:
            return
        L = obj.Location
        _state["thrown_until"] = 0.0
        _spawn(pawn, (L.X, L.Y, L.Z))
    except Exception:  # noqa: BLE001
        _log_once("burst-fail", "Saint at the burst failed: " + traceback.format_exc().splitlines()[-1])


@hook("Engine.GameInfo:PreCommitMapChange", Type.PRE)
def _before_map_change(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _state["skill_on"] = False
    try:
        from . import menudrones
        menudrones.clear("map change")
    except Exception:  # noqa: BLE001
        pass
    _destroy("map change")
    from . import recall
    recall.reset()


# ---------------------------------------------------------------- the heal (on Wilhelm while Saint is out)
def _heal(pc, on: bool) -> None:
    d = _find(*HEAL_SKILL)
    if d is None:
        _state["heal"] = "skill not loaded"
        _log_once("no-skill", f"{HEAL_SKILL[1]} not loaded (rebuild tools/wilhelm_gate.py): Saint does not heal")
        return
    manager = pc.GetSkillManager()
    active = bool(manager.IsSkillActive(SkillInstigator=pc, Definition=d))
    if on and not active:
        ok = manager.ActivateSkill(Definition=d, SkillInstigator=pc)
        _state["heal"] = f"activate returned {ok}, active {bool(manager.IsSkillActive(SkillInstigator=pc, Definition=d))}"
        _log(f"healing skill: {_state['heal']}")
    elif not on and active:
        try:
            manager.DeactivateSkill(SkillInstigator=pc, Definition=d)
        except Exception:  # noqa: BLE001
            pc.ServerDeactivateSkill(d)
        _state["heal"] = "ended"
        _log("healing skill: ended")


MOUNTED_SWITCH = "IsInMainMenu"


# Wolf's body particles came with the Wolf archetype Saint is spawned from, attached to his mesh (Mesh.Attachments,
# not the actor's Components): his scanner (Part_Drone_Scanning_Beam, the light always shining from Saint's front, user
# 2026-10-09 via `enforcer saintfx m1`) and his Engine hover jet. TPS's Saint has neither (his own body particles are
# BODY_FX, pool emitters): every particle on Saint's mesh is hidden, at spawn and from the 1 s tick (his AI may switch
# them on again)


def _hide_scanner(actor) -> None:
    n = 0
    names = []
    for att in actor.Mesh.Attachments:
        try:
            comp = att.Component
            if comp is None or comp.Class.Name != "ParticleSystemComponent" or comp.HiddenGame:
                continue
            comp.DeactivateSystem()
            comp.SetHidden(True)
            n += 1
            names.append(comp.Template.Name if comp.Template is not None else "None")
        except Exception:  # noqa: BLE001
            continue
    if n:
        _log_once("scanner", f"Wolf's mesh particles hidden on Saint: {names}")


def _retire_mounted(pawn) -> None:
    """The mounted Saint of the previous design (his pawn's menu Saint, shown by IsInMainMenu = 1) is switched off on
    every Wilhelm pawn, once: the switch kept its 1 and that Saint stayed in the world after the action skill
    (2026-10-07: the actor Saint was destroyed, a Saint still showed)."""
    key = pawn.Name
    if _state.get("mounted_off") == key:
        return
    try:
        from .body import _switch_safe
        why = _switch_safe(pawn)
        if why is not None:
            return
        pawn.ChangeInstanceDataSwitch(Switch=MOUNTED_SWITCH, NewValue=0)
        _state["mounted_off"] = key
        _log(f"mounted Saint switched off on {key}")
    except Exception:  # noqa: BLE001
        _log_once("mounted-fail", "switching the mounted Saint off failed: " + traceback.format_exc().splitlines()[-1])


# Auxiliary Tanks' duration: TPS adds it through Skill_AirPower's own SkillDuration effect (35 + 2 a grade,
# Init_AuxillaryTanks_DurationCalc); our action skill is Gaige's copy without it (user, 2026-10-08: "auxiliary tanks does
# not work"). Its InitialDuration follows the grade instead, kept right by the 1 s tick so every cast starts with it.
ACTION_SKILL_DEF = ("SkillDefinition", "WilhelmCopy_GD_Tulip_Mechromancer_Skills.Action.Skill_DeathTrap")
AUX_TANKS = ("SkillDefinition", "GD_Enforcer_Skills.Dreadnought.AuxillaryTanks")
BASE_DURATION, AUX_PER_GRADE = 35.0, 2.0


def _keep_duration(pc) -> None:
    d, aux = _find(*ACTION_SKILL_DEF), _find(*AUX_TANKS)
    if d is None or aux is None:
        return
    grade = int(pc.GetSkillGradeByDef(aux))                  # (PlayerSkillTree has no getter in BL2)
    want = BASE_DURATION + AUX_PER_GRADE * grade
    if abs(float(d.InitialDuration) - want) > 0.01:
        d.InitialDuration = want
        _log(f"action skill duration {want:g} s (Auxiliary Tanks grade {grade})")


def _skill_live(pc) -> bool:
    """His action skill is running: the controller's clock (-1 when none) or the skill instance on him."""
    try:
        if float(pc.ActionSkillTime) >= 0:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import hunterkiller
        return hunterkiller._live_skill(pc) is not None
    except Exception:  # noqa: BLE001
        return True                     # unreadable: never end the skill on a guess


def _sweep_orphans(pc, want: bool) -> None:
    """A Saint this state does not know (left by an earlier state: the stuck vehicle end, a mod reload) is retired,
    digistruct-out and all. A walk of the level's pawn list, only when the skill is not running and no Saint is
    remembered, once per pawn change (first tick, respawn, getting in or out of a vehicle)."""
    if want or _state["actor"] or _state.get("path") or time.monotonic() < _state.get("end_hold_until", 0.0):
        return
    try:
        key = pc.Pawn.Name if pc.Pawn is not None else None
    except Exception:  # noqa: BLE001
        key = None
    if key is None or _state.get("sweep_key") == key:
        return
    _state["sweep_key"] = key
    found = []
    p = pc.WorldInfo.PawnList
    while p is not None:
        try:
            if p.Class.Name == "WillowAIPawn" and not p.bDeleteMe and is_saint(p):
                found.append(p)
        except Exception:  # noqa: BLE001
            pass
        p = p.NextPawn
    if found:
        _destroy("orphaned Saint, skill not running", found)


def tick(pc) -> None:
    """From body's 1 s PlayerTick: one Saint while Wolf is out, none otherwise; the heal. In a vehicle too: his pawn is
    the vehicle's Driver (his_pawn)."""
    pawn = his_pawn(pc)
    if pawn is None or not character.is_wilhelm(pc):
        if _state["actor"]:
            _destroy("no Wilhelm pawn")
        return
    _retire_mounted(pawn)
    try:
        _keep_duration(pc)
    except Exception:  # noqa: BLE001
        _log_once("aux-fail", "Auxiliary Tanks duration failed: " + traceback.format_exc().splitlines()[-1])
    # a skill_on whose end never came through (the missed vehicle end above, or any other): two ticks in a row with
    # neither the skill's clock nor its skill instance running end it here, as its end hook would have
    if _state.get("skill_on"):
        if _skill_live(pc):
            _state["gone_ticks"] = 0
        else:
            _state["gone_ticks"] = _state.get("gone_ticks", 0) + 1
            if _state["gone_ticks"] >= 2:
                _end_skill("action skill ended (found gone by the tick: its end hook was missed)")
    # never a scan from here: a cast whose start this mod did not see (enabled mid-skill) still counts while his pet
    # slot holds a Wolf and the skill's clock runs
    want = bool(_state.get("skill_on")) or (float(pc.ActionSkillTime) >= 0 and _pet_wolf(pc) is not None)
    try:
        _sweep_orphans(pc, want)
        # the full scan (_actor / _saints: find_all twice) only when he is missing or the skill just ended: run
        # every second it was a once-a-second hitch (2026-10-07)
        if want:
            # thrown out (throw.py): he appears at his spawner's burst (on_burst); the tick spawns him only if no
            # burst came within THROWN_WAIT. The scan only when one was spawned and his path misses
            if (time.monotonic() >= _state.get("thrown_until", 0.0) and _state["spawn_failed"] < 3
                    and _current() is None and (not _state["actor"] or _actor() is None)):
                _spawn(pawn)
        elif time.monotonic() < _state.get("end_hold_until", 0.0):
            pass                                        # Zero Hour's anim still playing (dreadnought.py)
        elif _state.get("was_out") or _state["actor"]:
            saints = _known_saints()
            character.detail(f"saint: skill over: {len(saints)} Saint(s) found ({[a.Name for a in saints]}; last "
                             f"spawned {_state.get('actor')})")
            if saints:
                _destroy("action skill over", saints)
            else:
                _state.update(actor=None, path=None)
        _state["was_out"] = want
        s = _current()
        if s is not None:
            _hide_scanner(s)
        _heal(pc, want)
    except Exception:  # noqa: BLE001
        _log_once("tick-fail", "tick failed: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- TPS OzSupportDrone movement
def _s16(v: int) -> int:
    return ((int(v) + 32768) % 65536) - 32768


def _rotz(v, yaw_units):
    a = yaw_units * TO_RAD
    c, s = math.cos(a), math.sin(a)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c, v[2])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _len(a):
    return math.sqrt(_dot(a, a))


def _norm(a):
    n = _len(a)
    return _mul(a, 1.0 / n) if n > 1e-8 else (0.0, 0.0, 0.0)


def _rotation(v):
    """FVector::Rotation(): (pitch, yaw) in rotator units, appRound(atan2 * 65535 / 2pi)."""
    k = 65535 * 0.15915494
    return round(math.atan2(v[2], math.hypot(v[0], v[1])) * k), round(math.atan2(v[1], v[0]) * k)


def _vector(pitch, yaw):
    p, y = pitch * TO_RAD, yaw * TO_RAD
    return (math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p))


def _try_set(m, sock, zoom, A, yaw, view):
    """TrySet (R4.4): the offset is written first; only the zoom test can reject here."""
    m["offset"] = sock
    if zoom and view is not None:
        c = _rotz(sock, yaw)
        vp, vy = view
        if _dot(c, _vector(vp, vy)) > 0:                       # in front of the view
            return False
        right = _vector(vp, vy + int(90 * 182.04445))
        s1, s2 = _dot(c, right), _dot(_sub(m["pos"], A), right)
        if (s1 < 0 < s2) or (s1 > 0 > s2):                     # the other side from Saint
            return False
    return True


def _choose(m, zoom, A, yaw, view):
    """ChooseOffset (R4.2/R4.3): random-start ring; the normal list falls back to its first three in order."""
    socks = ZOOM if zoom else TO_FOLLOW
    i = random.randrange(len(socks))
    ok = False
    for _ in range(len(socks)):
        if _try_set(m, socks[i], zoom, A, yaw, view):
            ok = True
            break
        i = (i + 1) % len(socks)
    if not ok and not zoom:
        for k in range(len(ZOOM)):                             # reads ToFollow[k], not Emergency (R4.2)
            if _try_set(m, TO_FOLLOW[k], False, A, yaw, view):
                ok = True
                break
    if ok:
        m["radius"] = min(max(_len(m["offset"]), OFFSET_MIN), OFFSET_MAX)
        m["reached"] = False
        m["timer"] = 0.0
    return ok


def _zoomed(pawn) -> bool:
    try:
        w = pawn.Weapon
        return w is not None and int(w.ZoomState) != 0
    except Exception:  # noqa: BLE001
        return False


def _wish(m, pawn, A, yaw):
    o = _rotz(m["offset"], yaw)
    base_z = A[2]
    try:
        if int(pawn.Physics) == 2 and pawn.Velocity.Z > 0:    # rising in a jump: the socket height drops out
            base_z = A[2] - m["offset"][2]
    except Exception:  # noqa: BLE001
        pass
    return (A[0] + o[0], A[1] + o[1], base_z + o[2])


def _physcustom(m, A, W, dt):
    P0 = m["pos"]
    d = _sub(P0, A)
    if _dot(_sub(m["last"], A), _sub(m["last"], A)) <= 10.0 and m["reached"]:
        m["vel"] = _sub(m["vel"], _mul(m["vel"], DECEL * dt))
        return False
    m["last"] = A
    m["reached"] = False
    P = P0
    dd = _dot(d, d)
    if dd > OFFSET_MAX ** 2:
        P = _add(A, _mul(_norm(d), OFFSET_MAX - 5))
    elif dd < OFFSET_MIN ** 2:
        P = _add(A, _mul(_norm(d), OFFSET_MIN + 5)) if dd > 0.1 else W
    if _dot(_sub(P, W), _sub(P, W)) <= REACH ** 2 and _dot(_sub(P0, W), _sub(P0, W)) <= REACH ** 2:
        a = min(max(REACHED_ALPHA * dt, 0.0), 1.0)
        N = _add(P, _mul(_sub(W, P), a))
        m["reached"] = _dot(_sub(N, P0), _sub(N, P0)) < 100.0
        m["vel"] = _sub(m["vel"], _mul(m["vel"], DECEL * dt))
        m["pos"] = N
        return True
    rel = _sub(P, A)
    r = _len(rel)
    R = m["radius"]
    s = RADIUS_SPEED * dt
    R2 = min(r + s, R) if R > r else max(r - s, R)
    if R2 <= 1e-6:
        m["pos"] = P
        return True
    step = MAX_SPEED * dt / R2
    u, w = _norm(rel), _norm(_sub(W, A))
    ang = math.acos(min(1.0, max(-1.0, _dot(u, w))))
    if abs(ang) >= 1e-8:
        t = step / ang
        p1, y1 = _rotation(u)
        p2, y2 = _rotation(w)
        yi = y1 + int(_s16(y2 - y1) * t)
        pi_ = p1 + int((p2 - p1) * t)
        T = _add(A, _mul(_vector(pi_, yi), R2))
        m["vel"] = _sub(m["vel"], _mul(m["vel"], DECEL * dt))
        m["vel"] = _add(m["vel"], _mul(_norm(_sub(T, P)), ACCEL))
        if _len(m["vel"]) > MAX_SPEED:
            m["vel"] = _mul(_norm(m["vel"]), MAX_SPEED)
        Q = _add(P, _mul(m["vel"], dt))
        m["pos"] = _add(A, _mul(_norm(_sub(Q, A)), R2))
    else:
        m["pos"] = P
    return True


def _face(m, A, dt):
    tp, ty = _rotation(_sub(A, m["pos"]))
    b = min(max(ROT_ALPHA * dt, 0.0), 1.0)
    p, y = m["rot"]
    p += int(_s16(tp - p) * b)
    y += int(_s16(ty - y) * b)
    p = max(-PITCH_LIMIT, min(PITCH_LIMIT, p))
    m["rot"] = (p, y)
    if abs(y - ty) > 10:
        m["reached"] = False


def _lead(pawn, dt):
    v = pawn.Velocity
    dt = min(dt, 0.1)
    return (v.X * dt, v.Y * dt, v.Z * dt)


def frame(pc, dt: float) -> None:
    """Every PlayerTick: TPS's server tick (timer, zoom edge) and physCustom, then the engine is told how to get there.
    Each step is booked as `saint: <step>` by `enforcer perf` (diag.section; nothing booked with the window closed).
    2026-10-11 perf (2.5 ms a frame): engine reads made once a frame (his Mesh, Location; Wilhelm's Velocity only for
    the stutter probe's jump test), structs reused, unchanged particle moves skipped."""
    if not _state["actor"] or _state["broken"] or dt <= 0:
        return
    sec = diag.section
    t = time.perf_counter()
    try:
        pawn = his_pawn(pc)                             # in a vehicle: its Driver (he follows and heals Wilhelm)
        actor = _current()
        if actor is None and time.monotonic() >= _state.get("rescan", 0.0):
            _state["rescan"] = time.monotonic() + 0.25      # path lookup failed: a throttled scan instead
            actor = _actor()
            if actor is not None:
                _log_once("path-miss", f"Saint not found by path {_state.get('path')}: scanning (4/s at most)")
        t = sec("saint: current", t)
        if pawn is None or actor is None:
            return
        path = _state.get("path")
        if path:
            is_pawn = path[0] != "SkeletalMeshActorSpawnable"       # _remember's class: a pawn has a Mesh
        else:
            is_pawn = getattr(actor, "Mesh", None) is not None
        if time.monotonic() < _state.get("hold_until", 0.0):
            _drive(actor, (0.0, 0.0, 0.0), is_pawn)    # his summon: still where he appeared (the TPS glide starts after)
            t = sec("saint: drive", t)
            if _state.get("fx"):
                try:
                    _place_fx(actor, _fx_comp)
                except Exception:  # noqa: BLE001
                    pass
            t = sec("saint: place fx", t)
            try:
                _hide_scanner(actor)            # every frame of his summon hold: his AI switches Wolf's scanner on
            except Exception:  # noqa: BLE001
                pass
            t = sec("saint: hide scanner (hold)", t)
            try:
                _beam(actor, pawn, (0.0, 0.0, 0.0))     # his summon beam starts in this hold
            except Exception:  # noqa: BLE001
                _log_once("beam", "the heal beam failed: " + traceback.format_exc().splitlines()[-1])
            sec("saint: beam", t)
            return
        dt = min(dt, 0.1)
        L = pawn.Location
        A = (L.X, L.Y, L.Z)
        yaw = int(pawn.Rotation.Yaw)
        try:
            vr = pc.Rotation
            view = (int(vr.Pitch), int(vr.Yaw))
        except Exception:  # noqa: BLE001
            view = None
        S = actor.Location
        Sx, Sy, Sz = S.X, S.Y, S.Z
        t = sec("saint: read pawns", t)
        m = _state["m"]
        if m is None:
            m = {"offset": TO_FOLLOW[0], "radius": 0.0, "timer": 0.0, "reached": False, "zoom": False,
                 "vel": (0.0, 0.0, 0.0), "last": A, "pos": (Sx, Sy, Sz)}
            _choose(m, False, A, yaw, view)
            p, y = _rotation(_sub(A, m["pos"]))
            m["rot"] = (max(-PITCH_LIMIT, min(PITCH_LIMIT, p)), y)
            _state["m"] = m
        m["timer"] += dt
        if m["timer"] > CHANGE_DELAY:
            _choose(m, m["zoom"], A, yaw, view)
        zoom = _zoomed(pawn)
        if zoom and not m["zoom"]:
            _choose(m, True, A, yaw, view)
        m["zoom"] = zoom
        t = sec("saint: choose + zoom", t)
        W = _wish(m, pawn, A, yaw)
        t = sec("saint: wish", t)
        if _physcustom(m, A, W, dt):
            _face(m, A, dt)
        t = sec("saint: physcustom + face", t)
        # the engine moves him: PHYS_Projectile carries him by Velocity this tick, onto TPS's position
        P = m["pos"]
        shift = (P[0] - Sx, P[1] - Sy, P[2] - Sz)
        _drive(actor, (shift[0] / dt, shift[1] / dt, shift[2] / dt), is_pawn)
        if not m.get("checked") and m["timer"] > 1.0:
            m["checked"] = True
            _log(f"1 s in: {round(math.dist((Sx, Sy, Sz), P))} u behind TPS's position, physics "
                 f"{int(actor.Physics)}, speed {round(_len((actor.Velocity.X, actor.Velocity.Y, actor.Velocity.Z)))}")
        t = sec("saint: drive", t)
        _sample(m, actor, (Sx, Sy, Sz), dt)
        t = sec("saint: sample", t)
        rot = _trot(m["rot"][0], m["rot"][1])
        actor.Rotation = rot
        if is_pawn:
            actor.DesiredRotation = rot                # a pawn turns toward DesiredRotation: never against ours
        m["sent"] = (P, (m["rot"][0], m["rot"][1]))
        t = sec("saint: rotation", t)
        if _state.get("fx"):
            try:
                _place_fx(actor, _fx_comp, shift, actor.Mesh if is_pawn else None)
            except Exception:  # noqa: BLE001
                _log_once("fxplace", "placing Saint's particles failed: " + traceback.format_exc().splitlines()[-1])
        t = sec("saint: place fx", t)
        try:
            _beam(actor, pawn, shift)
        except Exception:  # noqa: BLE001
            _log_once("beam", "the heal beam failed: " + traceback.format_exc().splitlines()[-1])
        sec("saint: beam", t)
    except Exception:  # noqa: BLE001
        _state["broken"] = True
        _log("movement stopped: " + traceback.format_exc().splitlines()[-1])


def _sample(m, actor, S, dt) -> None:
    """Stutter probe, 2 s after spawn: how far he landed from where the last frame sent him (position) and how far his
    rotation moved off the one written (rotation fight), logged once over 120 frames. S: his location (x, y, z)."""
    sent = m.get("sent")
    if sent is None or m.get("sampled") or m["timer"] < 0.5 and not m.get("samples"):
        return
    (P0, R0) = sent
    R = actor.Rotation
    pos = math.dist(S, P0)
    rot = max(abs(_s16(int(R.Pitch) - R0[0])), abs(_s16(int(R.Yaw) - R0[1])))
    samples = m.setdefault("samples", [])
    samples.append((pos, rot, dt))
    if len(samples) >= 120:
        m["sampled"] = True
        ps, rs, ds = zip(*samples)
        _log(f"stutter probe (120 frames): position off by mean {sum(ps) / len(ps):.1f} max {max(ps):.1f} u; rotation "
             f"moved by mean {sum(rs) / len(rs):.0f} max {max(rs)} units; dt {min(ds) * 1000:.1f}..{max(ds) * 1000:.1f} ms")


def status(pc) -> str:
    m = _state["m"] or {}
    a = _actor()
    where = None
    if a is not None and pc is not None and pc.Pawn is not None:
        where = round(math.dist((a.Location.X, a.Location.Y, a.Location.Z),
                                (pc.Pawn.Location.X, pc.Pawn.Location.Y, pc.Pawn.Location.Z)))
    return (f"actor {_state['actor']}, {where} u from Wilhelm, Wolf out {_wolf_out(pc) if pc is not None else '?'}, "
            f"socket offset {m.get('offset')}, radius {round(m.get('radius', 0))}, reached {m.get('reached')}, "
            f"movement {'BROKEN' if _state['broken'] else 'ok'}, heal: {_state['heal']}")


HOOKS = [_no_damage, _before_map_change, _base_started, _skill_started, _base_ended, _skill_ended]
