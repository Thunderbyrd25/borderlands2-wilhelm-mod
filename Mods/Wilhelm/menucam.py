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
"""
import unrealsdk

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


def apply(his: bool) -> list:
    """His heights (his=True) or BL2's on every live definition; returns what changed."""
    changed = []
    for (cls, name), tabs in CAMERAS.items():
        for d in _definitions(cls, name):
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
    changed = apply(character.is_wilhelm(pc))
    if changed:
        _log(", ".join(changed))


def status() -> str:
    out = []
    for (cls, name) in CAMERAS:
        for d in _definitions(cls, name):
            out.append(f"{d._path_name()}: " + ", ".join(f"{float(v.RelativeCameraLocation.Z):g}" for v in d.TabViews))
    return "; ".join(out) or "no menu definitions resident"
