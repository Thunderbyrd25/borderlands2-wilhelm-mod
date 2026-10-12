"""
His throw-out, as TPS's ActionSkill_AirPower does it (research 2026-10-07): the throw animation (Anim_ThrowDrones,
our action skill's special move) and, THROW_DELAY later, two spawner projectiles from 80 u in front of him, Wolf's
SPLIT degrees left of his aim and Saint's SPLIT right. Each tumbles ~0.3 s, bursts (Digistruct_Completed_Part) and its
drone appears there:
  - Wolf: the spawner's own graph (Projectile_WolfSpawner, copied; saved as 'DeathTrap', so Gaige's pet slot binds
    him; Gaige's immediate population spawn is stubbed in the build);
  - Saint: the spawner's TPS-only spawn is stubbed; saint.py spawns him at the burst (WillowProjectile.Explode).
Fired from Python as the Jack mod fires its projectiles: a Behavior_SpawnProjectile made at runtime and applied to his
pawn, SpawnDirectionOverride = the throw's world direction.
"""
import math
import time
import traceback

import unrealsdk

from . import character

WOLF_SPAWNER = "GD_Enforcer_Skills.Projectiles.Projectile_WolfSpawner"
SAINT_SPAWNER = "GD_Enforcer_Skills.Projectiles.Projectile_SaintSpawner"
THROW_DELAY = 0.10
SPLIT = 19.0
START = (80.0, 0.0, 0.0)
WOLF_SPAWN_NODE = "Projectile_WolfSpawner.BehaviorProviderDefinition_1.Behavior_SpawnFromPopulationSystem_3"
WOLF_DROP = -50.0                      # TPS: Wolf appears 50 u under the burst
_state = {"due": None, "n": 0, "logged": set(), "wolf_burst": None, "wolf_only": False}


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        character.diag(f"throw: {msg}")


def schedule(wolf_only: bool = False) -> None:
    """His action skill started: the drones leave his hand THROW_DELAY from now (wolf_only: Scramble's new Wolf)."""
    _state["due"] = time.monotonic() + THROW_DELAY
    _state["wolf_only"] = wolf_only


def _direction(pitch: int, yaw: int, offset_deg: float):
    p = pitch * math.pi / 32768.0
    y = yaw * math.pi / 32768.0 + math.radians(offset_deg)
    return unrealsdk.make_struct("Vector", X=math.cos(p) * math.cos(y), Y=math.cos(p) * math.sin(y), Z=math.sin(p))


def _fire(pc) -> None:
    pawn = pc.Pawn
    if pawn is None:
        return
    r = pc.Rotation
    pitch = ((int(r.Pitch) + 32768) % 65536) - 32768
    fired = []
    pairs = ((WOLF_SPAWNER, -SPLIT),) if _state.get("wolf_only") else ((WOLF_SPAWNER, -SPLIT), (SAINT_SPAWNER, SPLIT))
    for path, side in pairs:
        try:
            pdef = unrealsdk.find_object("ProjectileDefinition", path)
        except ValueError:
            pdef = None
        if pdef is None:
            _log_once("missing:" + path, f"{path} not resident: no throw-out")
            continue
        from . import dreadnought
        beh = dreadnought.behavior("Behavior_SpawnProjectile", pawn, "WilhelmThrow")     # one, reused (2026-10-11)
        beh.ProjectileDefinition = pdef
        beh.NumProjectiles = 1
        beh.RelativeLocation = unrealsdk.make_struct("Vector", X=START[0], Y=START[1], Z=START[2])
        beh.SpawnDirectionOverride = _direction(pitch, int(r.Yaw), side)
        beh.ApplyBehaviorToContext(ContextObject=pawn, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                                   SelfObject=pawn, MyInstigatorObject=pawn, OtherEventParticipantObject=None,
                                   EventData=unrealsdk.make_struct("BehaviorParameters"))
        fired.append(path.rsplit("_", 1)[-1])
    _log_once("fired", f"threw {fired}")


def frame(pc) -> None:
    """From body's PlayerTick: fires a scheduled throw."""
    due = _state["due"]
    if due is None or time.monotonic() < due:
        return
    _state["due"] = None
    try:
        if character.is_wilhelm(pc):
            _fire(pc)
    except Exception:  # noqa: BLE001
        _log_once("fail", "throw failed: " + traceback.format_exc().splitlines()[-1])


WOLF_FACTORY = ("PopulationFactoryBalancedAIPawn", WOLF_SPAWNER + ".BehaviorProviderDefinition_1."
                "Behavior_SpawnFromPopulationSystem_3.PopulationFactoryBalancedAIPawn_0")


def _context(value: str):
    enum = unrealsdk.find_enum("EBehaviorContext")
    return unrealsdk.make_struct("BehaviorContextData", BehaviorContext=getattr(enum, value))


def _spawn_wolf(pawn, burst) -> None:
    """Wolf at his spawner's burst (TPS: 50 u under it), through his spawner's own factory, saved as 'DeathTrap' on
    Wilhelm so Gaige's pet slot binds him (DeathtrapActionSkill.SetInstanceData). The spawner's own population node
    is stubbed: its offset math put him ~29,000 u off in BL2 (2026-10-07)."""
    try:
        fac = unrealsdk.find_object(*WOLF_FACTORY)
    except ValueError:
        fac = None
    if fac is None:
        _log_once("no-factory", "Wolf's spawner factory not resident: no Wolf")
        return
    C = pawn.Location
    _state["n"] += 1
    # one per Wolf (a cast, a Scramble): the population node may keep spawn state of its own, so it is not reused
    beh = unrealsdk.construct_object("Behavior_SpawnFromPopulationSystem", pawn, f"WilhelmWolfSpawn_{_state['n']}", 0,
                                     None)
    beh.SpawnFactory = fac
    beh.SpawnLocOffset = unrealsdk.make_struct("Vector", X=burst[0] - C.X, Y=burst[1] - C.Y,
                                               Z=burst[2] - C.Z + WOLF_DROP)
    beh.bSaveActorReference = True
    beh.SavedReferenceName = "DeathTrap"
    beh.GameStageContext = _context("BCONTEXT_UseContextObject")
    beh.InstanceDataContext = _context("BCONTEXT_UseContextObject")
    beh.ApplyBehaviorToContext(ContextObject=pawn, KernelInfo=unrealsdk.make_struct("BehaviorKernelInfo"),
                               SelfObject=pawn, MyInstigatorObject=pawn, OtherEventParticipantObject=None,
                               EventData=unrealsdk.make_struct("BehaviorParameters"))
    _bind_wolf(pawn, burst)


def _bind_wolf(pawn, burst) -> None:
    """Gaige's pet slot: the spawn saves its actor through its InstanceDataContext, which did not resolve for the
    runtime behaviour (slot empty: no Wolf health / shield on his bar, 2026-10-07). The same call it makes, by hand:
    WillowPawn.SetInstanceData('DeathTrap') -> DeathtrapActionSkill.SetInstanceData (slot, PlayerMasterPRI, allegiance)."""
    skill = pawn.MyActionSkill
    if skill is None or getattr(skill, "DeathTrap", None) is not None:
        return
    from . import wolf as wolf_mod
    best, dist = None, None
    # the level's pawn list, not an object scan (2026-10-11 audit: a find_all over every AI pawn at each burst)
    for w in wolf_mod.wolves_in(pawn.WorldInfo):
        master = getattr(w, "PlayerMaster", None)
        if master is not None and master.Name not in (pawn.Name, getattr(pawn.Controller, "Name", None)):
            continue                             # another player's Wolf (unset: a fresh one, his)
        d = (w.Location.X - burst[0]) ** 2 + (w.Location.Y - burst[1]) ** 2 + (w.Location.Z - burst[2]) ** 2
        if dist is None or d < dist:
            best, dist = w, d
    if best is None:
        _log_once("wolf-none", "no Wolf after his burst's spawn")
        return
    data = unrealsdk.make_struct("InstanceDataUnion", Name="DeathTrap", Type=6, Object=best)
    pawn.SetInstanceData(data, True)
    from . import hunterkiller
    hunterkiller.on_wolf(pawn.Controller, best)
    bound = getattr(skill, "DeathTrap", None)
    _log_once("wolf-bound", f"Wolf {best.Name} at his burst ({round(dist ** 0.5)} u from it); pet slot "
                            f"{bound.Name if bound is not None else 'still empty'}")


WOLF_SPAWNER_LEAF = WOLF_SPAWNER.rsplit(".", 1)[-1]


def on_burst(obj) -> None:
    """Wolf's spawner bursts: Wolf appears there. From body's one WillowProjectile.Explode hook, the Definition already
    matched WOLF_SPAWNER_LEAF."""
    try:
        from mods_base import get_pc
        pc = get_pc()
        pawn = pc.Pawn if pc is not None else None
        if pawn is None or obj.Instigator is None or obj.Instigator.Name != pawn.Name:
            return
        L = obj.Location
        _spawn_wolf(pawn, (L.X, L.Y, L.Z))
    except Exception:  # noqa: BLE001
        _log_once("wolf-fail", "Wolf at the burst failed: " + traceback.format_exc().splitlines()[-1])


HOOKS = []
