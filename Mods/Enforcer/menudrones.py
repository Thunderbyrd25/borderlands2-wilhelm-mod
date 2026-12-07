"""
Wolf and Saint beside Wilhelm on the character-select cliff, as TPS's front end shows them (user, 2026-11-01).

TPS: his body class's 'IsInMainMenu' switch shows the pawn archetype's menu copies, Pawn_Enforcer.
SkeletalMeshComponent_173 (Wolf, Translation (-153.6, 92.8, 40.5), Scale 0.5) and _174 (Saint, (13.8, -150.2, 92.0),
yaw 3420, Scale 0.25). BL2's stand-in takes the switch (cybercommando.dress_standin sets it) but does not attach
switched components (his augment parts are swapped by hand for the same reason), so nothing showed. Here each is a
SkeletalMeshActorSpawnable (Saint's in-game route, saint.py) placed at the archetype component's offset in the
stand-in's frame, with that component's mesh, AnimSets, materials and scale (Saint: his own material and tree, as in
play). They go when another character is picked, the stand-in goes, or the map changes. Tracked by name only.
"""
import math
import traceback

import unrealsdk

from . import character

MENU_COPIES = (
    ("Wolf", "GD_Enforcer_Streaming.Pawn_Enforcer.SkeletalMeshComponent_173"),
    ("Saint", "GD_Enforcer_Streaming.Pawn_Enforcer.SkeletalMeshComponent_174"),
)
# Where they sit, in the stand-in's frame (X toward the camera, Y his right, Z up) and their scale. TPS's archetype
# offsets (Wolf (-153.6, 92.8, 40.5) x0.5, Saint (13.8, -150.2, 92.0) x0.25) were right for TPS's wider menu camera:
# BL2's frames him much closer, and Saint sat near the screen edge ("too far away", 2026-11-01). Saint's place is the
# user's, set live with the command below. `enforcer menudrone <wolf|saint> <x> <y> <z> [scale]` moves one live.
PLACE = {"Wolf": (-153.6, 92.8, 40.5, 0.5), "Saint": (-50.0, -100.0, 70.0, 0.25)}     # Saint: the user's, live
TAG = "WilhelmMenuDrone"
TO_RAD = 2.0 * math.pi / 65536.0
_state = {"actors": [], "standin": None}


def _log(msg: str) -> None:
    character.diag(f"menu drones: {msg}")


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _live(name: str):
    for a in unrealsdk.find_all("SkeletalMeshActorSpawnable", exact=True):
        if a.Name == name and not a.bDeleteMe:
            return a
    return None


def clear(why: str) -> None:
    from . import saint
    names, _state["actors"] = _state["actors"], []
    _state["standin"] = None
    if not names:
        return
    for name in names:
        try:
            a = _live(name)
            if a is not None:
                saint._kill(a)
        except Exception:  # noqa: BLE001
            pass
    _log(f"removed ({why})")


def sync(standin, wilhelm_at_menu: bool) -> None:
    """From the stand-in hooks: his drones beside the main menu's stand-in while it shows Wilhelm, none otherwise."""
    try:
        if not wilhelm_at_menu:
            if _state["actors"]:
                clear("another character or not the main menu")
            return
        if _state["standin"] == standin.Name and _state["actors"] and all(_live(n) for n in _state["actors"]):
            return
        clear("stand-in rebuilt")
        _spawn_all(standin)
    except Exception:  # noqa: BLE001
        _log("failed: " + traceback.format_exc().splitlines()[-1])


def _v(v) -> str:
    return f"({v.X:.0f}, {v.Y:.0f}, {v.Z:.0f})"


def _spawn_all(standin) -> None:
    cls = unrealsdk.find_class("SkeletalMeshActorSpawnable")
    L, yaw = standin.Location, int(standin.Rotation.Yaw)
    c, s = math.cos(yaw * TO_RAD), math.sin(yaw * TO_RAD)
    made = []
    for who, path in MENU_COPIES:
        arch = _find("SkeletalMeshComponent", path)
        if arch is None or arch.SkeletalMesh is None:
            _log(f"{who}: {path} not resident")
            continue
        tx, ty, tz, scale = PLACE[who]
        loc = unrealsdk.make_struct("Vector", X=L.X + tx * c - ty * s, Y=L.Y + tx * s + ty * c, Z=L.Z + tz)
        rot = unrealsdk.make_struct("Rotator", Pitch=0, Yaw=(yaw + int(arch.Rotation.Yaw)) & 0xFFFF, Roll=0)
        actor = standin.Spawn(cls, standin, TAG, loc, rot, None, True)
        if actor is None:
            _log(f"{who}: spawn failed")
            continue
        comp = actor.SkeletalMeshComponent
        comp.SetSkeletalMesh(arch.SkeletalMesh)
        comp.AnimSets = list(arch.AnimSets)
        # the archetype's own tree and materials: Saint's in-game ones (AnimTree_SupportDrone, the ethereal digistruct
        # material) are driven by Python every frame in play, and undriven here he shimmered and jittered (2026-11-01)
        tree = arch.AnimTreeTemplate
        mats = list(arch.Materials)
        if tree is not None:
            comp.SetAnimTreeTemplate(tree)
        for k, mat in enumerate(mats):
            if mat is not None:
                comp.SetMaterial(k, mat)
        actor.SetDrawScale(scale)
        try:
            comp.SetActorCollision(False, False)
        except Exception:  # noqa: BLE001
            pass
        made.append(actor.Name)
        _log(f"{who} spawned beside the menu stand-in ({arch.SkeletalMesh.Name}, offset ({tx:g}, {ty:g}, {tz:g}), scale {scale:g}, "
             f"tree {tree.Name if tree is not None else None}, materials {[m.Name if m else None for m in mats]}) at "
             f"({loc.X:.0f}, {loc.Y:.0f}, {loc.Z:.0f}); stand-in at ({L.X:.0f}, {L.Y:.0f}, {L.Z:.0f}) yaw {yaw}, its mesh "
             f"translation {_v(standin.PlayerMeshComp.Translation)} rotation yaw {int(standin.PlayerMeshComp.Rotation.Yaw)}"
             f" scale {float(standin.PlayerMeshComp.Scale):g}, DrawScale {float(standin.DrawScale):g}")
    _state["actors"] = made
    _state["standin"] = standin.Name


def command(words: list) -> str:
    """`enforcer menudrone <wolf|saint> <x> <y> <z> [scale]`: move one beside the main menu's stand-in, live."""
    if len(words) < 4:
        return "enforcer menudrone <wolf|saint> <x> <y> <z> [scale]; now " + ", ".join(
            f"{k} {v}" for k, v in PLACE.items())
    who = "Wolf" if words[0].lower().startswith("w") else "Saint"
    x, y, z = (float(w) for w in words[1:4])
    scale = float(words[4]) if len(words) > 4 else PLACE[who][3]
    PLACE[who] = (x, y, z, scale)
    standins = [a for a in unrealsdk.find_all("PlayerStandIn", exact=False) if not a.bDeleteMe]
    clear("moved from the console")
    from .cybercommando import _at_main_menu, _standin_is_wilhelm
    for st in standins:
        if st.PlayerMeshComp is not None and _standin_is_wilhelm(st) and _at_main_menu(st):
            _spawn_all(st)
            return f"{who} at ({x:g}, {y:g}, {z:g}) x{scale:g}"
    return f"{who} set to ({x:g}, {y:g}, {z:g}) x{scale:g} (no Wilhelm stand-in at the main menu to show it on)"
