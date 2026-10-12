"""
Gate 2: Wolf in the action skill's native pet slot.

His action skill is OUR copy of Gaige's ActionSkill_DeathTrap (a DeathtrapActionSkill; WilhelmCopy_ in GD_Wilhelm_SF),
the root of his own skill tree (tools/wilhelm_skills.py, 2026-10-04). Its graph spawns the pet through
Behavior_SpawnFromPopulationSystem_8.PopulationFactoryBalancedAIPawn_0.PawnBalanceDefinition and keeps the pawn in the
skill's DeathTrap slot; the gate build already sets that factory on Wolf's balance
(GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant), so Gaige's own skill is never touched (the
gate-2a runtime patch of her shared factory, and its co-op limit, are gone). `enforcer wolf off` still puts her
Deathtrap's balance on our copy, for a comparison run.

`enforcer wolf` logs every Wolf out (archetype, AI class, physics, health, distance to Wilhelm, ownership).
"""
import math
import random
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

FACTORY = ("PopulationFactoryBalancedAIPawn",
           "WilhelmCopy_GD_Tulip_Mechromancer_Skills.Action.ActionSkill_DeathTrap.BehaviorProviderDefinition_15."
           "Behavior_SpawnFromPopulationSystem_8.PopulationFactoryBalancedAIPawn_0")
DEATHTRAP_BALANCE = ("AIPawnBalanceDefinition", "GD_Tulip_Balance_SkillActors.DeathTrap.Pawn_Balance_DeathTrap")
WOLF_BALANCE = ("AIPawnBalanceDefinition", "GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant")
WOLF_ARCHETYPE = "GD_Cork_PersonalAssistant.Character.Pawn_Cork_PersonalAssistant"
RF_ROOTSET = 0x4000
RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000
SECOND_LOOK = 5.0
_state = {"seen": {}, "logged": set()}


def _log(msg: str) -> None:
    character.diag(f"wolf: {msg}")


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _path(obj) -> str:
    try:
        return obj._path_name() if obj is not None else "None"
    except Exception:  # noqa: BLE001
        return "?"


def point_factory(his: bool) -> str:
    """Our action skill's spawn factory on Wolf's balance (his=True) or on Gaige's Deathtrap's; returns what changed."""
    factory = _find(*FACTORY)
    if factory is None:
        return ""                       # GD_Wilhelm_SF not loaded yet
    want = _find(*(WOLF_BALANCE if his else DEATHTRAP_BALANCE))
    if want is None:
        if his and "no-balance" not in _state["logged"]:
            _state["logged"].add("no-balance")
            _log(f"{WOLF_BALANCE[1]} not resident: GD_Wilhelm_SF without Wolf (rebuild tools/wilhelm_gate.py)")
        return ""
    if his:
        try:
            if not int(want.ObjectFlags) & RF_ROOTSET:
                want.ObjectFlags = int(want.ObjectFlags) | RF_ROOTSET
        except Exception:  # noqa: BLE001
            pass
    cur = factory.PawnBalanceDefinition
    if cur is not None and cur._path_name() == want._path_name():
        return ""
    factory.PawnBalanceDefinition = want
    return f"action skill spawns {want.Name} (was {cur.Name if cur is not None else None})"


SAINT_MESH = "Skel_Wilhelm_SupportDrone"   # Saint is a pawn spawned from Wolf's archetype (saint.py): not a Wolf


WOLF_ARCHETYPE_LEAF = WOLF_ARCHETYPE.rsplit(".", 1)[-1]


def is_wolf(pawn) -> bool:
    """Every AI's patrol calls ask this: the archetype's name first, its path only on a match (2026-10-11 audit)."""
    try:
        arch = pawn.ObjectArchetype if pawn is not None else None
        if arch is None or arch.Name != WOLF_ARCHETYPE_LEAF or arch._path_name() != WOLF_ARCHETYPE:
            return False
        mesh = pawn.Mesh.SkeletalMesh if pawn.Mesh is not None else None
        return mesh is None or mesh.Name != SAINT_MESH
    except Exception:  # noqa: BLE001
        return False


def wolves_in(world_info) -> list:
    """Every live Wolf in the level's pawn list (no object scan)."""
    out = []
    p = world_info.PawnList if world_info is not None else None
    while p is not None:
        try:
            if p.Class.Name == "WillowAIPawn" and not p.bDeleteMe and is_wolf(p):
                out.append(p)
        except Exception:  # noqa: BLE001
            pass
        p = p.NextPawn
    return out


def wolves() -> list:
    out = []
    for pawn in unrealsdk.find_all("WillowAIPawn"):
        try:
            if pawn.Name.startswith("Default__") or int(pawn.ObjectFlags) & RF_DEAD:
                continue
            if is_wolf(pawn):
                out.append(pawn)
        except Exception:  # noqa: BLE001
            continue
    return out


def describe(pawn, pc) -> str:
    def get(f, default="?"):
        try:
            return f()
        except Exception:  # noqa: BLE001
            return default
    me = get(lambda: pc.Pawn, None)
    dist = get(lambda: round(math.dist((pawn.Location.X, pawn.Location.Y, pawn.Location.Z),
                                       (me.Location.X, me.Location.Y, me.Location.Z))))
    height = get(lambda: round(pawn.Location.Z - me.Location.Z))
    mind = get(lambda: pawn.MyWillowMind, None)
    return (f"{pawn.Name}: AIClass {get(lambda: pawn.AIClass.Name)}, physics {get(lambda: int(pawn.Physics))}, "
            f"health {get(lambda: round(pawn.GetHealth()))}/{get(lambda: round(pawn.GetMaxHealth()))}, "
            f"shield {get(lambda: round(pawn.GetShieldStrength()))}, {dist} u from Wilhelm ({height:+} u up), "
            f"speed {get(lambda: round(math.hypot(pawn.Velocity.X, pawn.Velocity.Y, pawn.Velocity.Z)))}, "
            f"controller {get(lambda: pawn.Controller.Class.Name)}, mind {mind.Name if mind is not None else None}, "
            f"target {get(lambda: _path(pawn.Controller.Enemy).rsplit('.', 1)[-1])}, "
            f"PlayerMaster {get(lambda: pawn.PlayerMaster.Name if pawn.PlayerMaster is not None else None)}, "
            f"PlayerMasterPRI {get(lambda: pawn.PlayerMasterPRI is not None)}, allegiance {get(lambda: _path(pawn.Allegiance).rsplit('.', 1)[-1])}")


def set_enabled(on: bool) -> None:
    """`enforcer wolf off`: his action skill spawns Gaige's Deathtrap again (a comparison run)."""
    _state["enabled"] = on


def tick(pc) -> None:
    """From body's 1 s PlayerTick: the factory for whoever plays, and the patrol hooks' gate. (The look at every Wolf
    around a cast, a find_all over every AI pawn each second for 7 s after the cast and 3 s after its end, was
    diagnostics only: gone 2026-10-11; `enforcer wolf` still describes them on demand.)"""
    note = point_factory(_state.get("enabled", True))
    if note:
        _log(note)
    try:
        set_patrol_gate(_wolf_may_be_out(pc))
    except Exception:  # noqa: BLE001
        set_patrol_gate(True)                       # unsure: the hooks on, as before the gate


def status(pc) -> str:
    factory = _find(*FACTORY)
    cur = factory.PawnBalanceDefinition if factory is not None else None
    lines = [f"factory {'not resident' if factory is None else 'spawns ' + (cur.Name if cur is not None else 'None')}"]
    lines += [describe(p, pc) for p in wolves()] or ["no Wolf out"]
    return "; ".join(lines)


# ---------------------------------------------------------------- his patrol around Wilhelm (TPS Action_Patrol)
# TPS's Action_Patrol has a PlayerMaster branch BL2's lacks (tps_re_wolf.md Q2 rule 8, Leon's reverse-engineering;
# docs/reference/leon_handoff): BL2 patrols only around a population den, so a den-less Wolf sat in PatrolWait and
# hovered in place (user, 2026-10-04: "in tps wolf and saint hover and fly around wilhelm when not in combat").
# Recreated as in Leon's port (mods/wilhelm/drones.py): GetPatrolState rule 5, GetRandomHomeLocation's PlayerMaster
# branch with AdjustFlyHeight, PatrolRandom.BeginState's patrol speed. Per action (R, half height), read from TPS's
# cooked Action_Patrol_248..251 (TPS-only PatrolRadius/HeightForPlayerMaster, which BL2 drops on load).
PATROL_MASTER = {"Action_Patrol_248": (1100.0, 550.0), "Action_Patrol_249": (500.0, 1024.0),
                 "Action_Patrol_250": (1100.0, 550.0), "Action_Patrol_251": (1100.0, 550.0)}
FLY_MIN_HEIGHT = 280.0          # AIClassDefinition.FlyMinHeightFromGround (TPS default)
PHYS_FLYING = 4
_patrol = {"logged": set()}


def _patrol_once(key: str, msg: str) -> None:
    if key not in _patrol["logged"]:
        _patrol["logged"].add(key)
        _log(msg)


# The patrol hooks' gate (2026-10-11 perf: GetPatrolState is asked by EVERY AI in the level, 376 calls a second at
# 139 us each with Saint and Wolf out, nearly all for enemies). The three hooks are enabled only while a Wolf may be
# out: from the action skill's start (saint._started) and the 1 s tick (his pet slot holds a pawn, the skill's clock
# runs, or a networked game, where another player's Wolf may patrol on this host: on as before). Off when none is,
# and with the mod (body.retire_all). Enabled / disabled from those calls only, never from a patrol hook.
_gate = {"on": False}
_wolf_pawns: dict = {}          # pawn name -> is a Wolf (decided once per pawn; names only, never UObjects)
WOLF_PAWNS_MAX = 512


def _wolf_may_be_out(pc) -> bool:
    from . import saint
    if saint._state.get("skill_on"):
        return True
    if pc is None:
        return False
    if int(pc.WorldInfo.NetMode) != 0:               # not NM_Standalone: other players' Wolves
        return True
    if pc.Pawn is None:
        return False                                  # the main menu (its ActionSkillTime is 0: read as "running")
    if float(pc.ActionSkillTime) >= 0:
        return True
    pawn = pc.Pawn
    skill = getattr(pawn, "MyActionSkill", None) if pawn is not None else None
    return skill is not None and getattr(skill, "DeathTrap", None) is not None


def set_patrol_gate(on: bool) -> None:
    if on == _gate["on"]:
        return
    try:
        for h in GATE_HOOKS:
            if on:
                h.enable()
            else:
                h.disable()
    except Exception:  # noqa: BLE001
        _patrol_once(f"gate-fail-{on}", "patrol hook gate failed: " + traceback.format_exc().splitlines()[-1])
        return
    _gate["on"] = on
    _wolf_pawns.clear()
    _patrol_once(f"gate-{on}", f"patrol hooks {'on: a Wolf may be out' if on else 'off: no Wolf out'}")


def disarm() -> None:
    """The mod turned off: its hooks are off, these too."""
    set_patrol_gate(False)


def _wolf_of(action):
    """The action's pawn when it is a Wolf, else None. Decided once per pawn (by name: his archetype and mesh do not
    change): an enemy's call costs its pawn and name reads and a dict lookup, not the archetype and mesh reads."""
    try:
        p = action.MyWillowPawn
        if p is None:
            return None
        key = p.Name
        known = _wolf_pawns.get(key)
        if known is None:
            known = is_wolf(p)
            if len(_wolf_pawns) >= WOLF_PAWNS_MAX:
                _wolf_pawns.clear()
            _wolf_pawns[key] = known
        return p if known else None
    except Exception:  # noqa: BLE001
        return None


def _call_original(func, args):
    guard = getattr(unrealsdk.hooks, "prevent_hooking_direct_calls", None)
    if guard is None:
        return func(args)
    with guard():
        return func(args)


def _vec(x, y, z):
    return unrealsdk.make_struct("Vector", X=x, Y=y, Z=z)


@hook("WillowGame.Action_Patrol:GetPatrolState", Type.PRE)
def _patrol_state(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """TPS rule 5: (Den or PlayerMaster) and TimeSeconds >= TimeOfNextRandomPatrol -> 'PatrolRandom'. BL2's own answer
    otherwise (rules 1-4 unchanged)."""
    wolf = _wolf_of(obj)
    if wolf is None:
        return None
    try:
        got = _call_original(func, args)
        name = str(got) if got is not None else ""
        if name == "PatrolWait" and wolf.PlayerMaster is not None and wolf.MyWillowMind.GetPopOpDen() is None:
            if float(wolf.WorldInfo.TimeSeconds) >= float(obj.TimeOfNextRandomPatrol):
                _patrol_once("state", "Wolf patrols around Wilhelm (TPS Action_Patrol rule 5)")
                return unrealsdk.hooks.Block, "PatrolRandom"
        return unrealsdk.hooks.Block, got
    except Exception as e:  # noqa: BLE001
        _patrol_once("state-fail", f"patrol state hook failed ({e}); BL2's answer kept")
        return None


@hook("WillowGame.Action_Patrol:GetRandomHomeLocation", Type.PRE)
def _patrol_home(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """TPS's PlayerMaster branch: L = master's location + uniform in a 2R x 2R square; flying: Z + [0, H/2) then
    AdjustFlyHeight (at least FlyMinHeightFromGround above GetPointOnGround)."""
    wolf = _wolf_of(obj)
    if wolf is None:
        return None
    try:
        if wolf.MyWillowMind.GetPopOpDen() is not None or wolf.PlayerMaster is None:
            return None
        mp = wolf.PlayerMaster.Pawn
        if mp is None:
            return None
        L = mp.Location
        arch = obj.ObjectArchetype.Name if obj.ObjectArchetype is not None else obj.Name
        r, h_half = PATROL_MASTER.get(str(arch), PATROL_MASTER["Action_Patrol_250"])
        h = 2.0 * h_half
        x = L.X + r * 2.0 * (random.random() - 0.5)
        y = L.Y + r * 2.0 * (random.random() - 0.5)
        z = L.Z
        if int(wolf.Physics) == PHYS_FLYING:
            z += 0.5 * random.random() * h
            g = obj.GetPointOnGround(_vec(x, y, z), FLY_MIN_HEIGHT)
            if g is not None and (g.X, g.Y, g.Z) != (0.0, 0.0, 0.0) and g.Z + FLY_MIN_HEIGHT > z:
                z = g.Z + FLY_MIN_HEIGHT
        else:
            g = obj.GetPointOnGround(_vec(x, y, z), h)
            if g is None or (g.X, g.Y, g.Z) == (0.0, 0.0, 0.0):
                return unrealsdk.hooks.Block, wolf.Location
            x, y, z = g.X, g.Y, g.Z
        _patrol_once("point", f"first patrol point: {math.hypot(x - L.X, y - L.Y):.0f} u out, {z - L.Z:+.0f} u up "
                              f"({arch}: R {r:.0f}, H {h:.0f})")
        return unrealsdk.hooks.Block, _vec(x, y, z)
    except Exception as e:  # noqa: BLE001
        _patrol_once("home-fail", f"patrol point hook failed ({e}); BL2's answer kept")
        return None


@hook("WillowGame.Action_Patrol:PatrolRandom.BeginState", Type.POST)
def _patrol_begin(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """TPS's PatrolRandom.BeginState adds SetPawnMovementSpeed(0 = STANCE_Patrol) and InvalidatePath."""
    if _wolf_of(obj) is None:
        return
    for call in (lambda: obj.SetPawnMovementSpeed(0), lambda: obj.InvalidatePath()):
        try:
            call()
        except Exception:  # noqa: BLE001
            pass


HOOKS: list = []
GATE_HOOKS = [_patrol_state, _patrol_home, _patrol_begin]     # set_patrol_gate, never the mod's enable
