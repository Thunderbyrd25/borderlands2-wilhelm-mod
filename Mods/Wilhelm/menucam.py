"""
His menu cameras: he stands about 203 units to Gaige's 165 (TPS scales his pawn by 1.08), so BL2's menu cameras frame
him low.

TPS (read 2026-10-03): its Quick Change machine (GD_GameSystemMachines.InteractiveObjects.CharacterCustomizationMachine)
plays one of three movie definitions by class: UI_Customization.Customization_Definition, _Claptrap, _Wilhelm. His is
the default with the cameras raised: the head tab (framed on the Head bone) z 65 -> 82, the body tab 20 -> 30, the
other two 40 -> 50; same distances. BL2's machine plays only the default, a map-cooked object (one per map with a
machine). TPS's inventory (UI_StatusMenu.StatusMenu_Definition) has no Wilhelm version (only Claptrap's, pulled back);
we raise it by the same 10 as his Quick Change body tabs (ours, not TPS's).

While the local player is Wilhelm these definitions hold his heights, otherwise BL2's (they are shared objects: a
Gaige session in the same game run must get hers back). Re-checked every second from body's PlayerTick, which runs
while walking up to a machine; a map change brings a fresh map-cooked copy with BL2's values.

Applied as the menu opens, to the definition that movie uses (WillowGFxMovie3D.InitFromDefinition / Start reads
My3DDefinition), not by a once-a-second search: two find_all calls every second were the 10-16 ms hitch every
character had (2026-10-07).
"""
import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

# (class, object name) -> {tab: (BL2's z, his z)}
CAMERAS = {
    ("CustomizationGFxDefinition", "Customization_Definition"): {0: (65.0, 82.0), 1: (20.0, 30.0), 2: (40.0, 50.0),
                                                                 3: (40.0, 50.0)},
    ("StatusMenuGFxDefinition", "StatusMenu_Definition"): {k: (40.0, 50.0) for k in range(8)},
}
RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000
_state = {"logged": set()}


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{character.TAG} menu camera: {msg}")


def _definitions(cls: str, name: str) -> list:
    out = []
    for d in unrealsdk.find_all(cls):
        try:
            if d.Name == name and not int(d.ObjectFlags) & RF_DEAD:
                out.append(d)
        except Exception:  # noqa: BLE001
            continue
    return out


def apply(his: bool, only=None) -> list:
    """His heights (his=True) or BL2's on every live definition, or on `only` (the opening movie's); returns what
    changed."""
    changed = []
    for (cls, name), tabs in CAMERAS.items():
        if only is not None:
            try:
                if only.Class.Name != cls or only.Name != name:
                    continue
            except Exception:  # noqa: BLE001
                continue
        for d in ([only] if only is not None else _definitions(cls, name)):
            views = d.TabViews
            for tab, (bl2_z, his_z) in tabs.items():
                if tab >= len(views):
                    continue
                loc = views[tab].RelativeCameraLocation
                z = float(loc.Z)
                want = his_z if his else bl2_z
                if abs(z - want) < 0.01:
                    continue
                if abs(z - bl2_z) > 0.01 and abs(z - his_z) > 0.01:
                    if (d._path_name(), tab) not in _state["logged"]:     # someone else's value: leave it
                        _state["logged"].add((d._path_name(), tab))
                        _log(f"{d._path_name()} tab {tab} z = {z:g}, neither BL2's nor his: left alone")
                    continue
                loc.Z = want
                changed.append(f"{name}[{tab}] {z:g}->{want:g}")
    return changed


def tick(pc) -> None:
    """Nothing per second any more (the hooks below)."""


def _opening(movie, when: str) -> None:
    try:
        d = movie.My3DDefinition
    except Exception:  # noqa: BLE001
        return
    if d is None:
        return
    pc = get_pc()
    changed = apply(pc is not None and character.is_wilhelm(pc), only=d)
    if changed:
        _log(f"{', '.join(changed)} ({when})")


@hook("WillowGame.WillowGFxMovie3D:InitFromDefinition", Type.PRE)
def _init_from_definition(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _opening(obj, "menu init")


@hook("WillowGame.CustomizationGFxMovie:Start", Type.PRE)
def _customization_start(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _opening(obj, "Quick Change start")


@hook("WillowGame.CustomizationGFxMovie:Start", Type.POST, hook_identifier="wilhelm_menucam_qc_post")
def _customization_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _opening(obj, "Quick Change started")


@hook("WillowGame.StatusMenuExGFxMovie:Start", Type.PRE)
def _status_start(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _opening(obj, "inventory start")


@hook("WillowGame.StatusMenuExGFxMovie:Start", Type.POST, hook_identifier="wilhelm_menucam_inv_post")
def _status_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _opening(obj, "inventory started")


HOOKS = [_init_from_definition, _customization_start, _customization_started, _status_start, _status_started]


def status() -> str:
    out = []
    for (cls, name) in CAMERAS:
        for d in _definitions(cls, name):
            out.append(f"{d._path_name()}: " + ", ".join(f"{float(v.RelativeCameraLocation.Z):g}" for v in d.TabViews))
    return "; ".join(out) or "no menu definitions resident"
