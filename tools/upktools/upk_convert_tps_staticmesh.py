"""
Convert TPS StaticMeshes that upk_copy_exports copied verbatim into a BL2 package.

    python upk_convert_tps_staticmesh.py <ours.upk> <source.upk> <out.upk> <mesh path> [...] [--bl2]

--bl2: the source is a BL2 package (BL2's layout already): only the offsets and object references are fixed. The
older upk_fix_tps_mesh_copy --bl2 re-pointed only materials that are EXPORTS of the source; Tundra's RockShard_03
names an imported material, kept its raw index (our Behavior_DebugMessage class import) and BL2 died calling a
material function on it in the mesh's PostLoad (call to 0x006E0075, 2026-10-08).

The copier remaps the tagged block only. A StaticMesh's native block keeps TPS's layout (8-byte packed positions, no
BL2 byte before the LightingGuid), an ABSOLUTE offset into TPS's file per LOD (RawTriangles) and TPS's object
indices (BodySetup, each element's Material). Unconverted, Nisha's Crackdown_Mesh made BL2 die in a memcpy while
loading her package (2026-10-08); upk_fix_tps_mesh_copy's pattern search found no offset in it.

The layout work is the Claptastic Voyage mod's cv_staticmesh.convert (parsed field by field, read back as BL2's).
Here the object references are re-pointed to our export / import of the same path (None when we have neither),
the data appended at EOF and the export entry re-pointed in place (a relayout follows in the gate).
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CV_TOOLS = os.path.join(HERE, "..", "..", "..", "borderlands2-claptastic-voyage-mod", "tools")
sys.path.insert(0, HERE)
sys.path.insert(0, CV_TOOLS)
import cv_staticmesh as sm                          # noqa: E402
from cvpkg import Package                           # noqa: E402
from upk_dump_props import Pkg                      # noqa: E402


def bl2_copy(pkg, i, new_off):
    """A BL2 mesh's own bytes with every LOD's RawTriangles offset re-pointed for placing at new_off."""
    e = pkg.exports[i - 1]
    s = sm.native_start(pkg, i)
    data = bytearray(pkg.buf[e.off:e.off + e.size])
    f = sm.parse(bytes(pkg.buf), s, e.off + e.size, tps=False)
    for lod in f["lods"]:
        if not (lod["raw"][0] & 0x01):
            at = lod["raw_pos"] - e.off
            struct.pack_into("<i", data, at + 12, new_off + at + 16)
    return data


def main(ours_path, tps_path, out_path, meshes, bl2=False):
    pkg = Package(ours_path)
    ours, tps = Pkg(ours_path), Pkg(tps_path)
    our_index = {ours.full_path(j + 1): j + 1 for j in range(len(ours.exports))}
    our_index.update({ours.full_path(-(i + 1)): -(i + 1) for i in range(len(ours.imports))})

    def remap(v, what):
        if v == 0:
            return 0
        path = tps.full_path(v)
        w = our_index.get(path, 0)
        print(f"    {what}: {path} -> {path if w else 'None'}")
        return w

    for mesh in meshes:
        i = our_index.get(mesh)
        if not i or i < 0:
            raise SystemExit(f"{mesh}: not an export of {ours_path}")
        new_off = len(pkg.buf)
        data = bl2_copy(pkg, i, new_off) if bl2 else bytearray(sm.convert(pkg, i, new_off))
        props_len = sm.native_start(pkg, i) - pkg.exports[i - 1].off
        f = sm.parse(bytes(data), props_len, len(data), tps=False)
        print(f"  {mesh}: {len(f['lods'])} LOD(s), {pkg.exports[i - 1].size} -> {len(data)} bytes at {new_off}")
        at = props_len + 28                              # Bounds (28), then BodySetup
        struct.pack_into("<i", data, at, remap(struct.unpack_from("<i", data, at)[0], "BodySetup"))
        for lod in f["lods"]:
            for el_pos, vals in lod["elements"]:
                struct.pack_into("<i", data, el_pos, remap(vals[0], "element material"))
        pkg.buf += data
        struct.pack_into("<ii", pkg.buf, pkg.exports[i - 1].entry_pos + 32, len(data), new_off)
        pkg.exports[i - 1].off, pkg.exports[i - 1].size = new_off, len(data)
    with open(out_path, "wb") as fh:
        fh.write(bytes(pkg.buf))
    print("wrote", out_path)


if __name__ == "__main__":
    pos = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(pos[0], pos[1], pos[2], pos[3:], bl2="--bl2" in sys.argv)
