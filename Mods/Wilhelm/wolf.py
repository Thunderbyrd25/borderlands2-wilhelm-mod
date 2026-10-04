"""
Gate 2: Wolf in the action skill's native pet slot.

His action skill is still Gaige's: her real ActionSkill_DeathTrap (a DeathtrapActionSkill), from her streaming package,
which loads on demand through the SkillTreePath his class copied from hers. Its graph spawns the pet through
Behavior_SpawnFromPopulationSystem_8.PopulationFactoryBalancedAIPawn_0.PawnBalanceDefinition (Pawn_Balance_DeathTrap)
and keeps the pawn in the skill's DeathTrap slot. The Jack mod repointed that one reference in its own copy of the
graph (docs/DEVLOG "Clone combat"). For the gate, while the local player is Wilhelm, the mod points Gaige's own factory
at Wolf's balance (GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant, copied from TPS into
GD_Wilhelm_SF by tools/wilhelm_gate.py), and back at hers otherwise: it is a shared object, and a Gaige in the same
game run needs her Deathtrap. Known gate limit: co-op with a Gaige (one factory for both). His own action skill (the
skills port) removes it.

Every Wolf seen is logged once when he appears and again 5 s later (archetype, AI class, physics, health, distance
to Wilhelm, ownership), so a test run reports what he does. `wilhelm wolf` logs the same on demand.
"""
import math
import time

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

FACTORY = ("PopulationFactoryBalancedAIPawn",
           "GD_Tulip_Mechromancer_Skills.Action.ActionSkill_DeathTrap.BehaviorProviderDefinition_15."
           "Behavior_SpawnFromPopulationSystem_8.PopulationFactoryBalancedAIPawn_0")
DEATHTRAP_BALANCE = ("AIPawnBalanceDefinition", "GD_Tulip_Balance_SkillActors.DeathTrap.Pawn_Balance_DeathTrap")
WOLF_BALANCE = ("AIPawnBalanceDefinition", "GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant")
WOLF_ARCHETYPE = "GD_Cork_PersonalAssistant.Character.Pawn_Cork_PersonalAssistant"
RF_ROOTSET = 0x4000
RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000
SECOND_LOOK = 5.0
_state = {"seen": {}, "logged": set()}


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{character.TAG} wolf: {msg}")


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
    """Gaige's spawn factory on Wolf's balance (his=True) or back on her Deathtrap's; returns what changed."""
    factory = _find(*FACTORY)
    if factory is None:
        return ""                       # her skill package is not loaded yet (it loads with the skill tree)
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


def wolves() -> list:
    out = []
    for pawn in unrealsdk.find_all("WillowAIPawn"):
        try:
            if pawn.Name.startswith("Default__") or int(pawn.ObjectFlags) & RF_DEAD:
                continue
            if _path(pawn.ObjectArchetype) == WOLF_ARCHETYPE:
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
    """`wilhelm wolf off`: his action skill spawns Gaige's Deathtrap again (a comparison run)."""
    _state["enabled"] = on


def tick(pc) -> None:
    """From body's 1 s PlayerTick: the factory for whoever plays, and a look at every Wolf."""
    note = point_factory(character.is_wilhelm(pc) and _state.get("enabled", True))
    if note:
        _log(note)
    now = time.monotonic()
    live = set()
    for pawn in wolves():
        key = _path(pawn)
        live.add(key)
        first = _state["seen"].get(key)
        if first is None:
            _state["seen"][key] = now
            _log("appeared: " + describe(pawn, pc))
        elif first > 0 and now - first >= SECOND_LOOK:
            _state["seen"][key] = -1.0          # looked twice
            _log(f"{SECOND_LOOK:.0f} s in: " + describe(pawn, pc))
    for key in [k for k in _state["seen"] if k not in live]:
        del _state["seen"][key]
        _log(f"{key.rsplit('.', 1)[-1]} gone")


def status(pc) -> str:
    factory = _find(*FACTORY)
    cur = factory.PawnBalanceDefinition if factory is not None else None
    lines = [f"factory {'not resident' if factory is None else 'spawns ' + (cur.Name if cur is not None else 'None')}"]
    lines += [describe(p, pc) for p in wolves()] or ["no Wolf out"]
    return "; ".join(lines)


# --- what his hits do (2026-10-04: the trace showed his rockets reaching enemies' TakeDamage and SetHealth, but the
# user saw no damage; this logs the amount and the target's health before / after, once per hit, the first 40) ----
_hits = {"pending": {}, "logged": 0}
HIT_LOG_LIMIT = 40


def _from_wolf(instigator) -> bool:
    try:
        pawn = instigator.Pawn if instigator is not None else None
        return pawn is not None and _path(pawn.ObjectArchetype) == WOLF_ARCHETYPE
    except Exception:  # noqa: BLE001
        return False


@hook("Engine.Pawn:TakeDamage", Type.PRE)
def _hit_pre(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _hits["logged"] >= HIT_LOG_LIMIT or not _from_wolf(args.EventInstigator):
        return
    try:
        _hits["pending"][obj.Name] = (float(args.DamageAmount), float(obj.GetHealth()), float(obj.GetShieldStrength()))
    except Exception:  # noqa: BLE001
        pass


@hook("Engine.Pawn:TakeDamage", Type.POST)
def _hit_post(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    before = _hits["pending"].pop(obj.Name, None)
    if before is None:
        return
    _hits["logged"] += 1
    try:
        hp, sh = float(obj.GetHealth()), float(obj.GetShieldStrength())
        _log(f"hit #{_hits['logged']} on {obj.Name} ({_path(obj.ObjectArchetype).rsplit('.', 1)[-1]}): damage {before[0]:.1f} "
             f"by {_path(args.DamageCauser).rsplit('.', 1)[-1]}; health {before[1]:.0f} -> {hp:.0f} / "
             f"{float(obj.GetMaxHealth()):.0f}, shield {before[2]:.0f} -> {sh:.0f}")
    except Exception as e:  # noqa: BLE001
        _log(f"hit on {obj.Name}: {e}")


HOOKS = [_hit_pre, _hit_post]
