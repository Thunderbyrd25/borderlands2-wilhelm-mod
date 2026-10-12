"""
GD_Wilhelm_SF's own objects kept resident for the session (the Jack mod's rooting.py, ported 2026-10-03).

BL2 keeps a character's on-demand package alive through the ObjectReferencer cooked into it, held by the pawn data
manager while the package counts as loaded. His package is registered by NAME only (package.py), so nothing holds it,
and UE3's garbage collection (every map load, and periodically) frees every object no live actor references. His own
pawn content survives because his pawn uses it; Wolf's did not: the second test session logged "Pawn_Balance_
PersonalAssistant not resident" at the first tick after the map loaded, and the first session, which caught the
balance before the collection, crashed on the cast (Array.h 605) with whatever of Wolf's graph was already gone.

Fix: our own ObjectReferencer in Transient, RF_RootSet, referencing every object of his namespaces (paths read from
the .upk's export table, which our relayout tool puts at the end of the file). Built right after the package loads,
before any collection, and re-checked from the tick against a sentinel only rooting keeps alive (Wolf's balance);
if it is ever gone, the package is loaded again and the referencer rebuilt. Inherited copies (WilhelmCopy_*) are not
rooted: those his objects use stay reachable through them.
"""
import os
import struct
import time
import traceback

import unrealsdk
from unrealsdk import construct_object

from . import character

REFERENCER = "Wilhelm_Root"
# his namespaces in GD_Wilhelm_SF (tools/wilhelm_package.py OWN_NAMESPACES + RENAMED)
OWN = ("GD_Enforcer_Streaming", "Char_Co_Enforcer", "Anim_Co_Enforcer", "Anim_Co_1st_Person", "Anim_Co_VengeanceCannon",
       "Anim_EnforcerSoldier", "CD_Heads_Enforcer_MainGame", "cd_skins_enforcer_maingame", "GD_Cork_PersonalAssistant",
       "GD_Balance_SkillActors", "Weap_Co_WilhelmDrone", "Anim_Co_WilhelmDrone", "GD_ProbeShared", "GD_Enforcer_Skills",
       "CD_Wilhelm_Head_Default", "CD_Wilhelm_Skin_Default", "GD_DefaultCustoms_Wilhelm",
       # his class mods (classmods.py): a saved COM decodes through these by path, so none may be collected
       "GD_Wilhelm_ClassMods", "GD_Wilhelm_ItemGrades", "GD_Wilhelm_Itempools", "Item_Wilhelm_ClassMods")
# inherited copies Python uses (Saint's exit, body and beam particles, his Probe sounds): rooted so a level's
# collection can't take them
EXTRA = ("WilhelmCopy_FX_CREA_Constructor.Particles.Digistruct_Completed_Part", "WilhelmCopy_Ake_Mon_Probe",
         "WilhelmCopy_FX_CREA_Drone.Particles.Part_Drone_Reflective_Shield_Small_On",
         "WilhelmCopy_FX_CREA_EXPLoader.Particles.Part_Loader_EyeGlow",
         "WilhelmCopy_FX_CREA_Drone.Particles.Part_Probe_HoverJet_Loop",
         "WilhelmCopy_FX_CO_Enforcer.Particles.PS_Saint_HoverJet",
         "WilhelmCopy_FX_MysteryMeat.Particles.GameData.Part_Drone_ShieldBeam",
         "WilhelmCopy_GD_CoordinatedEffects.Digistruct_In_Saint",
         "WilhelmCopy_FX_CO_Enforcer.Particles.PS_Energize_Flash",
         "WilhelmCopy_FX_CO_Enforcer.Particles.PS_Overcharge_Nova",
         "WilhelmCopy_FX_CO_Enforcer.Particles.PS_ZeroHour_Explosion",
         "WilhelmCopy_FX_CO_Enforcer.Particles.PS_LaserGuided_Target",
         "WilhelmCopy_GD_SupportDrone.Anims.Anim_Overcharge",
         "WilhelmCopy_GD_SupportDrone.Anims.Anim_ZeroHour",
         "GD_Enforcer_Skills.Projectiles.ZeroHour_HealingZone",
         "GD_Enforcer_Skills.Projectiles.ZeroHour_HealingZone_InitialFire",
         "GD_ProbeShared.FiringModes.FireMode_ProbeShared_Shield",
         "GD_Enforcer_Skills.Particles.Part_ZeroHour_RegenRing",
         "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_Overcharge_Nova",
         "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_Energize_Zap_01",
         "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_ZeroHour",
         "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_LaserGuided_Lock",
         "WilhelmCopy_Ake_Mon_Probe.Ak_Play_Mon_Probe_Jet_Digi_Start",
         "WilhelmCopy_Ake_Mon_Probe.Ak_Play_Mon_Probe_Jet_End_Saint",
         "WilhelmCopy_Ake_Cork_VOBD.Cork_VOBD_PL_Enforcer.Ak_Play_VOBD_Cork_Enforcer_PL_VO_Mod_00",
         "WilhelmCopy_Ake_Cork_VOBD.Cork_VOBD_PL_Enforcer.Ak_Play_VOBD_Cork_Enforcer_PL_VO_Mod_01",
         "WilhelmCopy_Ake_Cork_VOBD.Cork_VOBD_PL_Enforcer.Ak_Play_VOBD_Cork_Enforcer_PL_VO_Mod_02",
         "WilhelmCopy_Ake_Cork_VOBD.Cork_VOBD_PL_Enforcer.Ak_Play_VOBD_Cork_Enforcer_PL_VO_Mod_04",
         "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_VengeanceCannon_Equip",
         "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_VengeanceCannon_Unequip",
         "WilhelmCopy_Ake_Cork_FX_Player_Enforcer.Ak_Play_Cork_FX_Enforcer_Vengeance_Fire",
         "GD_Enforcer_Skills.Projectiles.Projectile_VengeanceCannon",
         "WilhelmCopy_Weap_Co_Vengeance.GestaltDef_VengeanceCannon_GestaltSkeletalMesh",
         "GD_Enforcer_Streaming.AnimTree_VengeanceCannon3rdP",
         "Anim_Co_1st_Person.1st_Person_Enforcer_VengeanceCannon",
         "GD_Enforcer_Streaming.Anims1st.WeaponAnim_VengeanceCannon_Equip",
         "GD_Enforcer_Streaming.Anims1st.WeaponAnim_VengeanceCannon_Fire",
         "GD_Enforcer_Streaming.Anims1st.WeaponAnim_VengeanceCannon_PutDown",
         "FX_WEP_Alien.Particles.Part_AR_Alien_Incediary_Muzzleflash",
         "GD_Enforcer_Streaming.Character.EnforcerInjuredDefinitionOverride",
         "WilhelmCopy_FX_CO_Wep_Laser.Particles.Muzzle.Part_Laser_Muzzle_Incendiary",
         # the class mods' card texts (classmods.py appends them to BL2's global presentation lists)
         "WilhelmCopy_GD_AttributePresentation.Skills_Enforcer", "WilhelmCopy_GD_AttributePresentation.ClassMods_Only")
SKIP_CLASSES = {"Package", "Class", "ShaderCache", "ObjectReferencer"}
SENTINEL = ("AIPawnBalanceDefinition", "GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant")
RF_ROOTSET = 0x4000
PROBE_SECONDS = 5.0
_state = {"exports": None, "rooted": 0, "next_probe": 0.0, "reloads": 0}


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{character.TAG} rooting: {msg}")


def _parse_exports(path: str) -> list:
    """(class name, object path) of every export in his namespaces; only the file's tail (the tables) is read."""
    with open(path, "rb") as f:
        head = f.read(4096)
        n = struct.unpack_from("<i", head, 12)[0]
        pos = 16 + (n if n > 0 else -2 * n)
        _flags, nc, no, ec, eo, ic, io = struct.unpack_from("<IiiiIiI", head, pos)
        base = min(no, io, eo)
        f.seek(base)
        t = f.read()
    names = []
    p = no - base
    for _ in range(nc):
        n = struct.unpack_from("<i", t, p)[0]
        p += 4
        if n < 0:
            names.append(t[p:p + (-n) * 2].decode("utf-16-le")[:-1])
            p += (-n) * 2
        else:
            names.append(t[p:p + n].decode("latin1")[:-1])
            p += n
        p += 8
    imports = []
    p = io - base
    for _ in range(ic):
        _cp, _cpn, _cn, _cnn, pk, nm, ni = struct.unpack_from("<iiiiiii", t, p)
        p += 28
        imports.append((pk, names[nm] + (f"_{ni - 1}" if ni else "")))
    exports = []
    p = eo - base
    for _ in range(ec):
        cls, _sup, outer, nm, ni, _arche, _fl, _sz, _off, _ef, ncount = struct.unpack_from("<iiiiiiQiiIi", t, p)
        p += 48 + 4 * ncount + 20
        exports.append((cls, outer, names[nm] + (f"_{ni - 1}" if ni else "")))

    def opath(i: int) -> str:
        parts = []
        while i > 0:
            parts.append(exports[i - 1][2])
            i = exports[i - 1][1]
        return ".".join(reversed(parts))

    def cname(i: int) -> str:
        return "Class" if i == 0 else imports[-i - 1][1] if i < 0 else exports[i - 1][2]

    out = []
    for j, (cls, outer, _name) in enumerate(exports):
        c = cname(cls)
        pth = opath(j + 1)
        if c not in SKIP_CLASSES and (pth.split(".")[0] in OWN or any(pth == x or pth.startswith(x + ".")
                                                                        for x in EXTRA)):
            out.append((c, pth))
    return out


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:  # noqa: BLE001
        try:
            return unrealsdk.find_object("Object", path)
        except Exception:  # noqa: BLE001
            return None


def _referencer():
    try:
        return unrealsdk.find_object("ObjectReferencer", "Transient." + REFERENCER)
    except Exception:  # noqa: BLE001
        pass
    transient = unrealsdk.find_object("Package", "Transient")
    ref = construct_object("ObjectReferencer", transient, REFERENCER, RF_ROOTSET)
    if not int(ref.ObjectFlags) & RF_ROOTSET:
        ref.ObjectFlags = int(ref.ObjectFlags) | RF_ROOTSET
    return ref


def refresh(reason: str) -> str:
    """(Re)build the referencer from whatever of his is resident."""
    from . import package
    t0 = time.perf_counter()
    if _state["exports"] is None:
        try:
            _state["exports"] = _parse_exports(os.path.join(package.CONTENT, package.PACKAGE + ".upk"))
        except Exception:  # noqa: BLE001
            _state["exports"] = []
            _log("export table unreadable: " + traceback.format_exc().splitlines()[-1])
    found, missing = [], 0
    for cls, path in _state["exports"]:
        obj = _find(cls, path)
        if obj is None:
            missing += 1
        else:
            found.append(obj)
    try:
        ref = _referencer()
        ref.ReferencedObjects = found
        _state["rooted"] = len(ref.ReferencedObjects)
    except Exception:  # noqa: BLE001
        _state["rooted"] = 0
        _log("referencer failed: " + traceback.format_exc().splitlines()[-1])
    note = (f"{reason}: {_state['rooted']} of his objects rooted ({missing} of {len(_state['exports'])} not resident) "
            f"in {1000 * (time.perf_counter() - t0):.0f} ms")
    _log(note)
    return note


def probe() -> None:
    """From the tick: the sentinel gone means the package was collected anyway; load it again and re-root."""
    now = time.monotonic()
    if now < _state["next_probe"]:
        return
    _state["next_probe"] = now + PROBE_SECONDS
    if _find(*SENTINEL) is not None:
        return
    from . import package
    _state["reloads"] += 1
    if _state["reloads"] > 3:
        return
    _log(f"{SENTINEL[1]} gone: reloading {package.PACKAGE} (#{_state['reloads']})")
    try:
        unrealsdk.load_package(os.path.join(package.CONTENT, package.PACKAGE + ".upk"))
    except Exception as e:  # noqa: BLE001
        _log(f"reload failed: {e}")
        return
    refresh("after a reload")


def status() -> str:
    return (f"{_state['rooted']} rooted; sentinel {'resident' if _find(*SENTINEL) is not None else 'GONE'}; "
            f"reloads {_state['reloads']}")
