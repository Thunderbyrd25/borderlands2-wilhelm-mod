"""
His seated poses in vehicles and on turrets (the tester, 2026-10-12: "animations in cars and the cannon are messed up").

BL2 plays a crew member's poses as SpecialMove_Vehicle anims (Driver_Idle, Gunner_Enter_Right, Turret_Idle, ...) out of
an AnimSet that WillowVehicle.AddCrewAnimSetToOccupant puts on the occupant. It picks that set from the vehicle's
VehicleClassDefinition.CrewAnimSetLookupTable by the pawn archetype's name (Mappings: CharacterName -> TheAnimSet: the
four base classes' Pawn_Soldier / Pawn_Siren / Pawn_Mercenary / Pawn_Assassin, and on the cannon and Bandit turret a
'None' entry, the bandit rig), then from the body class's DLCVehicleAnimSetMappings (Gaige's and Krieg's way in).
His pawn is Pawn_Enforcer and his body class (TPS's BodyClass_Enforcer) has no DLC mappings, so: Runner / Technical /
DLC vehicles gave him no crew set (his on-foot tree in the seat), the cannon and Bandit turret the bandit rig's. TPS's
own crew sets for him are for its vehicles (GD_MoonBuggy_Streaming.AnimSets.AnimSets_MoonBuggy: Pawn_Enforcer ->
Anim_Enforcer_MoonBuggy) and none of them reaches BL2's.

The Jack mod's fix (its package v84 + skills._vehicle_anim_tick): Axton's sets, as Jack's rig has every one of their
track bones. So has Wilhelm's: the Soldier crew sets (LightRunner_ / BanditTechnical_ / BanditTurret_Soldier,
Anim_Cannon_Soldier) and his own Anim_Enforcer_Base all track the same 27 bones, Root .. R_Toe, in the same order (read
from BL2's GD_Runner/GD_BTech_Streaming_SF, Frost_Dynamic, SouthernShelf_Dynamic and TPS's GD_Enforcer_Streaming_SF,
2026-10-12). Every table gets a Pawn_Enforcer entry with its Pawn_Soldier set, before any 'None' fallback entry, from
the vehicle itself as it spawns, seats a driver or adds a crew set (no search: the table is the vehicle's own, and its
sets are resident with it). The entry is his alone (no other pawn has that name), so it stays: a remote Wilhelm in
co-op gets it too, and nothing has to be put back when someone else is played. The Jack mod's tick rebuilds these
tables keeping every entry it does not own, ours included.
"""
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

CREW_NAME = character.PAWN_ARCHETYPE.rsplit(".", 1)[-1]        # Pawn_Enforcer: what the tables are keyed on
DONOR = "Pawn_Soldier"                                          # Axton: same 27 track bones
_state = {"logged": set()}


def _log_once(key, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        character.diag(f"vehicle crew anims: {msg}")


def ensure(vehicle) -> None:
    """His entry on this vehicle's crew table (idempotent; a table already carrying one is left alone)."""
    try:
        definition = vehicle.VehicleDef
        table = definition.CrewAnimSetLookupTable if definition is not None else None
    except Exception:  # noqa: BLE001  not a WillowVehicle with a class definition
        return
    if table is None:
        return
    try:
        maps = list(table.Mappings)
        names = [str(m.CharacterName) for m in maps]
        if CREW_NAME in names:
            return
        if DONOR not in names:
            _log_once(("nodonor", table._path_name()), f"{table._path_name()} has no {DONOR} entry; left alone "
                      f"({', '.join(names)})")
            return
        donor = maps[names.index(DONOR)].TheAnimSet
        if donor is None:
            return
        new = [unrealsdk.make_struct("VehicleCrewAnimSetMapping", CharacterName=m.CharacterName, TheAnimSet=m.TheAnimSet)
               for m in maps]
        at = names.index("None") if "None" in names else len(new)        # before the bandit-rig fallback
        new.insert(at, unrealsdk.make_struct("VehicleCrewAnimSetMapping", CharacterName=CREW_NAME, TheAnimSet=donor))
        table.Mappings = new
        _log_once(("patched", table._path_name()), f"{table._path_name()} gives {CREW_NAME} {donor.Name}")
    except Exception:  # noqa: BLE001
        _log_once(("fail", str(getattr(table, "Name", "?"))), "crew table fix failed: "
                  + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowVehicle:PostBeginPlay", Type.POST, hook_identifier="enforcer_vehicle_spawn")
def _vehicle_spawned(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    ensure(obj)


@hook("WillowGame.WillowVehicle:SitDriver", Type.PRE, hook_identifier="enforcer_vehicle_sit")
def _vehicle_sit(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    ensure(obj)


@hook("WillowGame.WillowVehicle:AddCrewAnimSetToOccupant", Type.PRE, hook_identifier="enforcer_vehicle_crew")
def _vehicle_crew(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    ensure(obj)


HOOKS = [_vehicle_spawned, _vehicle_sit, _vehicle_crew]
