"""
Re-link object references inside the streaming package in place (same-length
int edits, no export moves).

After the TPS particle systems were imported, two kinds of pointer were left
dangling by the UPK Explorer pass:

  * Doppelganger_Summon_Alt / Doppelganger_DeSummon_Alt had their
    ParticleEffects[].ParticleSystem slots NULLed on the earlier import (the
    systems did not exist in the file yet).
  * PS_DigiJacks_DeRez's cube emitters reference the imports
    FX_CharacterAbilities.Materials.Mat_DigistructCube_Face /
    .Smesh.DigistructCube_Group_Smesh, which BL2 does not carry under those
    names; the file has Deathtrap's Mat_DigistructCube_Face and cube mesh
    (the _Orange variant) as exports. The TPS mesh copy is NOT usable (see
    MODULE_LINKS) and must be stubbed out with upk_neutralize.py.

Usage:  python upk_link_particles.py <streaming.upk> [--fix]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402

# (export path, property name, [array element index or None], new target export path)
EFFECT_SLOTS = {
    "GD_Quince_CoordEffects.Player.Doppelganger_Summon_Alt": [
        "FX_ENV_InteractiveObjects.Particles.EmergencyTeleportOutpostRespawn_Part",
        "Quince_FX.Particles.Part_DigiJack_Spawn_Shock",
        "FX_Shared_Digistruct.Particles.Misc.Part_Digistruct_Background_Lines",
    ],
    "GD_Quince_CoordEffects.Player.Doppelganger_DeSummon_Alt": [
        "Quince_FX.Particles.PS_DigiJacks_DeRez",
    ],
}
MODULE_LINKS = {
    # Deathtrap's cube master carries BL2's Color_Multiply default (orange);
    # its Slag instance is (1.64, 0.09, 5.0); the purple TPS's bars have.
    ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_3", "Material"): "FX_Tulip_CHAR_Mechromancer.Materials.Mat_DigistructCube_Slag",
    ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_5", "Material"): "FX_Tulip_CHAR_Mechromancer.Materials.Mat_DigistructCube_Slag",
    # The Spikes streaks: BL2's shader map for TPS's Mat_Math_Based_Spark+
    # Distortion renders them yellow (constants come from the map); the
    # Constructor digistruct spark (Startup import) is the blue-white one.
    ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleRequired_4", "Material"): "FX_CREA_Constructor.Materials.Math_Based_Spark_INST",
    # Both cube emitters use Deathtrap's BL2 cube-group mesh: UPK Explorer's
    # copy of TPS's Quince_FX.Meshes.DigistructCube_Group_Smesh came out 26
    # bytes short with a re-serialised trailer, and BL2 hangs forever at
    # "Searching for downloadable content" loading it (bisected 2026-09-12).
    ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleTypeDataMesh_0", "Mesh"): "FX_Tulip_CHAR_Mechromancer.Mesh.DigistructCube_Group_Smesh_Orange",
    ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleTypeDataMesh_2", "Mesh"): "FX_Tulip_CHAR_Mechromancer.Mesh.DigistructCube_Group_Smesh_Orange",
}
# --tps-mesh: the TPS cube mesh after upk_fix_packed_mesh.py has rewritten its
# packed positions (the bars TPS's burst is made of; Orange is small cubes).
TPS_MESH_LINKS = {
    ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleTypeDataMesh_0", "Mesh"): "Quince_FX.Meshes.DigistructCube_Group_Smesh",
    ("Quince_FX.Particles.PS_DigiJacks_DeRez.ParticleModuleTypeDataMesh_2", "Mesh"): "Quince_FX.Meshes.DigistructCube_Group_Smesh",
}


def main(path, fix, tps_mesh=False):
    p = Package(path)
    links = dict(MODULE_LINKS)
    if tps_mesh:
        links.update(TPS_MESH_LINKS)
    d = p.buf
    by_path = {}
    for j in range(len(p.exports)):
        try:
            by_path[p.obj_path(j + 1)] = j + 1
        except Exception:
            pass
    for i in range(len(p.imports)):   # imports resolve too (negative indices)
        try:
            by_path.setdefault(p.obj_path(-(i + 1)), -(i + 1))
        except Exception:
            pass

    def name(at):
        return p.name(struct.unpack_from("<i", d, at)[0])

    def ref_name(v):
        if v == 0:
            return "None"
        return p.obj_path(v) if v > 0 else "import:" + p.obj_path(v)

    def props(pos, end):
        out = []
        while pos < end:
            n = name(pos)
            pos += 8
            if n == "None":
                return out, pos
            typ = name(pos)
            pos += 8
            size, idx = struct.unpack_from("<ii", d, pos)
            pos += 8
            if typ in ("StructProperty", "ByteProperty"):
                pos += 8
            out.append((n, typ, pos, size))
            pos += 1 if typ == "BoolProperty" else size
        return out, pos

    changes = 0

    def set_ref(at, target_path, what):
        nonlocal changes
        old = struct.unpack_from("<i", d, at)[0]
        new = by_path.get(target_path)
        if new is None:
            print(f"   !! {what}: target {target_path} is neither an export nor an import in this file")
            return
        if old == new:
            print(f"   ok {what} already -> {target_path}")
            return
        print(f"   {what}: {ref_name(old)} -> {target_path}")
        if fix:
            struct.pack_into("<i", d, at, new)
        changes += 1

    for eff_path, targets in EFFECT_SLOTS.items():
        j = by_path.get(eff_path)
        if j is None:
            print(f"missing {eff_path}")
            continue
        e = p.exports[j - 1]
        pl, _ = props(e["off"] + 4, e["off"] + e["size"])
        arr = next((x for x in pl if x[0] == "ParticleEffects"), None)
        if arr is None:
            print(f"{eff_path}: no ParticleEffects array")
            continue
        _, _, st, size = arr
        cnt = struct.unpack_from("<i", d, st)[0]
        print(f"{eff_path.split('.')[-1]}: ParticleEffects[{cnt}]")
        q = st + 4
        for k in range(cnt):
            sub, q = props(q, st + size)
            slot = next((x for x in sub if x[0] == "ParticleSystem"), None)
            trig = next((struct.unpack_from("<f", d, x[2])[0] for x in sub if x[0] == "TriggerTime"), 0.0)
            if slot is None:
                print(f"   [{k}] (trigger {trig:.3f}) has no ParticleSystem tag; the NULL dropped the property; cannot relink in place")
                continue
            if k < len(targets):
                set_ref(slot[2], targets[k], f"[{k}] (trigger {trig:.3f})")

    for (mod_path, prop), target in links.items():
        j = by_path.get(mod_path)
        if j is None:
            print(f"missing {mod_path}")
            continue
        e = p.exports[j - 1]
        pl, _ = props(e["off"] + 4, e["off"] + e["size"])
        x = next((x for x in pl if x[0] == prop), None)
        if x is None:
            print(f"{mod_path}: no {prop} property")
            continue
        set_ref(x[2], target, f"{mod_path.split('.')[-1]}.{prop}")

    print(f"{changes} pointer(s) {'rewritten' if fix else 'to rewrite (run with --fix)'}")
    if fix and changes:
        open(path, "wb").write(bytes(d))
        print("wrote", path)


if __name__ == "__main__":
    main(sys.argv[1], "--fix" in sys.argv, "--tps-mesh" in sys.argv)
