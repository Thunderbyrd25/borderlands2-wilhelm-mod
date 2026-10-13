"""
His menu cameras: he stands about 203 units to Gaige's 165 (TPS scales his pawn by 1.08), so BL2's menu cameras frame
him low.

TPS (read 2026-10-03): its Quick Change machine (GD_GameSystemMachines.InteractiveObjects.CharacterCustomizationMachine)
plays one of three movie definitions by class: UI_Customization.Customization_Definition, _Claptrap, _Wilhelm. His is
the default with the cameras raised: the head tab (framed on the Head bone) z 65 -> 82, the body tab 20 -> 30, the
other two 40 -> 50; same distances. BL2's machine plays only the default, a map-cooked object (one per map with a
machine). TPS's inventory (UI_StatusMenu.StatusMenu_Definition) has no Wilhelm version (only Claptrap's, pulled back).

Every third-person menu camera (inventory, fast travel, Quick Change) also adds the player CLASS's
ExtraClipPostTranslate to the definition's RelativeCameraLocation (read 2026-10-13 from both exes: the native
WillowPlayerPawn::CalcThirdPersonMenuCam, BL2 0x118e430 / TPS 0x1088220, is the same code in both games: camera =
pawn Location + rotation * (RelativeCameraLocation + PlayerController.PlayerClass.ExtraClipPostTranslate), FOV
2*atan(tan(35 deg) * 0.5625) = 43 deg in both). His class is built from Gaige's, so it carried her (-5, -20, -5);
TPS's CharClass_Enforcer (TPS Startup, GD_Enforcer.Character.CharClass_Enforcer) has (0, -15, 30): his menu cameras
sat 35 lower, 5 farther and 5 to the side. His class gets TPS's value (keep_class); that replaced our own +10 on the
inventory (fast travel: (-175,-85,40) + (0,-15,30) = (-175,-100,70), as in TPS; was (-180,-105,35)).

While the local player is Wilhelm these definitions hold his heights, otherwise BL2's (they are shared objects: a
Gaige session in the same game run must get hers back). Re-checked every second from body's PlayerTick, which runs
while walking up to a machine; a map change brings a fresh map-cooked copy with BL2's values.

Applied as the menu opens, to the definition that movie uses (WillowGFxMovie3D.InitFromDefinition / Start reads
My3DDefinition), not by a once-a-second search: two find_all calls every second were the 10-16 ms hitch every
character had (2026-10-07).
"""
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

# (class, object name) -> {tab: (BL2's z, his z)}
CAMERAS = {
    ("CustomizationGFxDefinition", "Customization_Definition"): {0: (65.0, 82.0), 1: (20.0, 30.0), 2: (40.0, 50.0),
                                                                 3: (40.0, 50.0)},
}
# PlayerClassDefinition.ExtraClipPostTranslate, added to every third-person menu camera offset: TPS's CharClass_Enforcer
# (TPS Startup) and Gaige's CharClass_Mechromancer (Tulip_Startup_SF), which his class is cloned from
EXTRA_CLIP_TPS = (0.0, -15.0, 30.0)
EXTRA_CLIP_GAIGE = (-5.0, -20.0, -5.0)
RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000
_state = {"logged": set(), "def": None, "probe": 0, "probe_at": 0.0}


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


def keep_class(cd) -> str:
    """TPS's ExtraClipPostTranslate on his class (CharClass_Wilhelm only: shared by every Wilhelm, never by Gaige);
    re-asserted because construct_object over the existing class reinitialises it from Gaige's."""
    if cd is None or not character.our_class(cd):
        return ""
    v = cd.ExtraClipPostTranslate
    old = (float(v.X), float(v.Y), float(v.Z))
    if all(abs(a - b) < 0.01 for a, b in zip(old, EXTRA_CLIP_TPS)):
        return ""
    v.X, v.Y, v.Z = EXTRA_CLIP_TPS
    msg = f"{cd.Name}.ExtraClipPostTranslate {old} -> {EXTRA_CLIP_TPS} (TPS CharClass_Enforcer)"
    _log(msg)
    return msg


def tick(pc) -> None:
    """Nothing per second any more (the hooks below)."""


def _opening(movie, when: str) -> None:
    try:
        d = movie.My3DDefinition
    except Exception:  # noqa: BLE001
        return
    if d is None:
        return
    _state["def"] = d
    pc = get_pc()
    his = pc is not None and character.is_wilhelm(pc)
    if his:
        try:
            keep_class(pc.PlayerClass)
        except Exception:  # noqa: BLE001
            pass
    changed = apply(his, only=d)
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


def _vec(v) -> str:
    return f"({float(v.X):.1f}, {float(v.Y):.1f}, {float(v.Z):.1f})"


def _rot(r) -> str:
    return f"(pitch {int(r.Pitch)}, yaw {int(r.Yaw)}, roll {int(r.Roll)})"


def arm_probe() -> str:
    """`enforcer menucam probe`: the next third-person menu camera (inventory, fast travel, Quick Change) is logged
    once it has settled (1 s after its first frame)."""
    _state["probe"], _state["probe_at"] = 1, 0.0
    return "probe armed: open the inventory / fast travel / Quick Change and wait a second"


@hook("WillowGame.WillowPlayerPawn:CalcThirdPersonMenuCam", Type.POST, hook_identifier="wilhelm_menucam_probe")
def _menu_cam_probe(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if not _state["probe"]:
        return
    now = time.monotonic()
    if not _state["probe_at"]:
        _state["probe_at"] = now + 1.0
        return
    if now < _state["probe_at"]:
        return
    _state["probe"] = 0
    try:
        pc = obj.Controller
        cd = pc.PlayerClass if pc is not None else None
        d = _state["def"]
        rows = [
            f"definition {d._path_name() if d is not None else None}",
            f"camera loc {_vec(pc.CurrentThirdPersonMenuCamLoc)} rot {_rot(pc.CurrentThirdPersonMenuCamRot)}"
            f" FOV {float(pc.CurrentThirdPersonMenuCamFOV):.2f}",
            f"pawn {obj.Name} loc {_vec(obj.Location)} rot {_rot(obj.Rotation)}",
            f"collision height {float(obj.CylinderComponent.CollisionHeight):.2f}"
            f" radius {float(obj.CylinderComponent.CollisionRadius):.2f}",
            f"eye height base {float(obj.BaseEyeHeight):.2f} current {float(obj.EyeHeight):.2f}",
            f"DrawScale {float(obj.DrawScale):.3f} DrawScale3D {_vec(obj.DrawScale3D)}"
            f" mesh translation {_vec(obj.Mesh.Translation) if obj.Mesh is not None else None}",
            f"class {cd._path_name() if cd is not None else None} ExtraClipPostTranslate"
            f" {_vec(cd.ExtraClipPostTranslate) if cd is not None else None}",
        ]
        L, C = obj.Location, pc.CurrentThirdPersonMenuCamLoc
        rows.append(f"camera - pawn loc ({float(C.X - L.X):.1f}, {float(C.Y - L.Y):.1f}, {float(C.Z - L.Z):.1f})")
        for row in rows:
            _log("probe: " + row)
    except Exception:  # noqa: BLE001
        _log("probe failed: " + traceback.format_exc().splitlines()[-1])


# First-person eye (read 2026-10-13 from both exes; same code in both games, only the field offsets move):
# APawn::GetPawnViewLocation (BL2 0x114bed0 / TPS 0x103f260) = Location + (0, 0, EyeHeight) + WalkBob while
# bUpdateEyeheight, else Location + (0, 0, BaseEyeHeight); WillowPlayerPawn::CalcCamera (0x118dec0 / 0x10831d0) uses it
# in first person (plus camera-anim offsets only). The per-tick updater (0x115bbe0 / 0x1042380) interpolates
# EyeHeight to BaseEyeHeight, scales it by (1 + EyeHeightModifier: sprint -0.02 in both) and clamps it to the
# cylinder. Crouched BaseEyeHeight = min(0.8 * CrouchHeight, CrouchHeight - 10) (script, same in both). No DrawScale
# term and no class field (InitialEyeHeightModifierSpeed is 10 on TPS's CharClass_Enforcer and Gaige's class alike).
# TPS's Pawn_Enforcer (= ours, = Athena's Pawn_Gladiator): BaseEyeHeight 71, CollisionHeight 81.01, CrouchHeight 50
# (class default) -> eye 152.0 above the ground standing, 50 + 40 = 90 crouched. Gaige: 62 / 80 -> 142.
TPS_EYE = {"BaseEyeHeight": 71.0, "CollisionHeight": 81.01, "CrouchHeight": 50.0, "standing": 152.01, "crouched": 90.0}


def _get(obj, attr, fmt="{:.2f}"):
    try:
        v = getattr(obj, attr)
        return fmt.format(float(v)) if fmt else str(v)
    except Exception:  # noqa: BLE001
        return "?"


def eye_probe(pc) -> list:
    """`enforcer view probe`: the live first-person eye against the pawn and the ground, and every input of it."""
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        return ["no pawn"]
    rows = []
    L = pawn.Location
    cyl = pawn.CylinderComponent
    half = float(cyl.CollisionHeight) if cyl is not None else 0.0
    try:
        V = pawn.GetPawnViewLocation()
        rows.append(f"GetPawnViewLocation - pawn loc ({float(V.X - L.X):.2f}, {float(V.Y - L.Y):.2f},"
                    f" {float(V.Z - L.Z):.2f}); above ground {float(V.Z - L.Z) + half:.2f}")
    except Exception as e:  # noqa: BLE001
        rows.append(f"GetPawnViewLocation failed: {e}")
    try:
        C = pc.PlayerCamera.CameraCache.POV.Location
        rows.append(f"camera POV - pawn loc ({float(C.X - L.X):.2f}, {float(C.Y - L.Y):.2f}, {float(C.Z - L.Z):.2f});"
                    f" above ground {float(C.Z - L.Z) + half:.2f}; behind view {bool(pc.bBehindView)}")
    except Exception as e:  # noqa: BLE001
        rows.append(f"camera POV failed: {e}")
    rows.append(f"pawn {pawn._path_name()} archetype {pawn.ObjectArchetype._path_name() if pawn.ObjectArchetype else None}")
    rows.append(f"BaseEyeHeight {_get(pawn, 'BaseEyeHeight')} EyeHeight {_get(pawn, 'EyeHeight')} bUpdateEyeheight"
                f" {_get(pawn, 'bUpdateEyeheight', None)} crouched {_get(pawn, 'bIsCrouched', None)}"
                f" EyeHeightModifier {_get(pawn, 'EyeHeightModifier')} applied {_get(pawn, 'AppliedEyeHeightModifier')}")
    rows.append(f"collision height {half:.2f} radius {_get(cyl, 'CollisionRadius')} CrouchHeight"
                f" {_get(pawn, 'CrouchHeight')} CrouchRadius {_get(pawn, 'CrouchRadius')} CrouchedPct"
                f" {_get(pawn, 'CrouchedPct')} DrawScale {_get(pawn, 'DrawScale', '{:.3f}')} DrawScale3D"
                f" {_vec(pawn.DrawScale3D)} mesh translation {_vec(pawn.Mesh.Translation) if pawn.Mesh else None}")
    cd = pc.PlayerClass
    if cd is not None:
        rows.append(f"class {cd._path_name()} InitialEyeHeightModifierSpeed {_get(cd, 'InitialEyeHeightModifierSpeed')}"
                    f" CrouchedPct {_get(cd, 'CrouchedPct')} ExtraClipPostTranslate {_vec(cd.ExtraClipPostTranslate)}")
    try:
        bc = pawn.BodyClass
        rows.append(f"body class {bc._path_name() if bc else None} CrouchHeight {_get(bc, 'CrouchHeight')}")
    except Exception:  # noqa: BLE001
        pass
    if character.is_wilhelm(pc):
        rows.append(f"TPS (Pawn_Enforcer): BaseEyeHeight {TPS_EYE['BaseEyeHeight']:g}, collision height"
                    f" {TPS_EYE['CollisionHeight']:g}, eye above ground {TPS_EYE['standing']:g} standing /"
                    f" {TPS_EYE['crouched']:g} crouched")
    return rows


HOOKS = [_init_from_definition, _customization_start, _customization_started, _status_start, _status_started,
         _menu_cam_probe]


def status() -> str:
    out = []
    cd = character.class_def()
    if cd is not None:
        out.append(f"{cd.Name}.ExtraClipPostTranslate {_vec(cd.ExtraClipPostTranslate)}")
    for (cls, name) in CAMERAS:
        for d in _definitions(cls, name):
            out.append(f"{d._path_name()}: " + ", ".join(f"{float(v.RelativeCameraLocation.Z):g}" for v in d.TabViews))
    return "; ".join(out) or "no menu definitions resident"
