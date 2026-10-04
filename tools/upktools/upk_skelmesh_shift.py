"""
Move a cooked SkeletalMesh's geometry by a constant offset: every vertex position of every LOD,
plus the native Bounds and the tagged ReferencePoseBounds origins. Bones are untouched, so the
mesh still follows its skeleton; only where the surface sits changes.

    python upk_skelmesh_shift.py <in.upk> <out.upk> <mesh path> <dx> <dy> <dz>

Written 2026-09-16 for the Vault Hunter heads re-used on Jack: Axton's body carries his neck and
his heads stop 2-7 units above Jack's collar, so they are lowered a little instead of grafting a
neck (a neck section broke head textures in game). Run upk_relayout.py afterwards.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_mic_merge_parent import top_tags  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_skelmesh_add_neck import BONE, encode_lod, parse_mesh  # noqa: E402


def main(src, dst, mesh, dx, dy, dz):
    d = [float(dx), float(dy), float(dz)]
    p, pkg = Package(src), Pkg(src)
    e, pos, t, hdr, bones, lods, after = parse_mesh(p, mesh)
    n = 0
    for L in lods:
        verts = []
        for b in L["verts"]:
            b = bytearray(b)
            x, y, z = struct.unpack_from("<fff", b, 16)
            struct.pack_into("<fff", b, 16, x + d[0], y + d[1], z + d[2])
            verts.append(bytes(b))
            n += 1
        L["verts"] = verts
    native = bytearray()
    ox, oy, oz = struct.unpack_from("<fff", t, 0)
    native += struct.pack("<fff", ox + d[0], oy + d[1], oz + d[2]) + t[12:28]
    native += t[28:hdr["bones_at"] - 4]                          # materials, origin, rot origin (unchanged)
    native += t[hdr["bones_at"] - 4:hdr["bones_at"] + BONE * len(bones)]
    native += struct.pack("<ii", hdr["depth"], len(lods))
    raw_fixups = []
    for L in lods:
        start = len(native)
        native += encode_lod(L)
        raw_fixups.append(start + L["raw_hdr_at"])
    native += t[after:]
    # tagged block: ReferencePoseBounds.Origin moves too
    idx = pkg.find(mesh)
    hdr_len = 8 if is_component_class(pkg.class_of(idx)) else 4
    tags, none_at = top_tags(pkg, pkg.t, e["off"], hdr_len, pos)
    tagged = bytearray(pkg.t[e["off"]:pos])
    for nm, s, en in tags:
        if nm != "ReferencePoseBounds":
            continue
        q = s + 32
        while True:
            inner = pkg.names[struct.unpack_from("<i", pkg.t, q)[0]]
            if inner == "None":
                break
            typ = pkg.names[struct.unpack_from("<i", pkg.t, q + 8)[0]]
            size = struct.unpack_from("<i", pkg.t, q + 16)[0]
            val = q + 24 + (8 if typ in ("StructProperty", "ByteProperty") else 0)
            if inner == "Origin":
                x, y, z = struct.unpack_from("<fff", pkg.t, val)
                struct.pack_into("<fff", tagged, val - e["off"], x + d[0], y + d[1], z + d[2])
            q = val + size
    blob = bytearray(bytes(tagged) + bytes(native))
    data = bytearray(pkg.t)
    new_off = len(data)
    for at in raw_fixups:
        struct.pack_into("<I", blob, len(tagged) + at + 12, new_off + len(tagged) + at + 16)
    data += blob
    entry = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, entry + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{mesh}: {n} vertices moved by {d}; wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:7])
