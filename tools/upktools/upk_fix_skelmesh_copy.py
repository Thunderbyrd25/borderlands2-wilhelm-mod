"""
Finish a SkeletalMesh that upk_copy_exports.py copied with its native block verbatim.

    python upk_fix_skelmesh_copy.py <ours.upk> <source.upk> <mesh path> [--materials=<path>[,<path>...]] [--dry]

The copier remaps the tagged properties only. A cooked SkeletalMesh's native block (BL2 and TPS
serialise it the same way; measured on Gaige's, Jack's heads and the pocket watch, 2026-09-16):
    FBoxSphereBounds(28)  Materials: count + int32 object indices  Origin(12)  RotOrigin(12)
    RefSkeleton: count + FMeshBone{Name(8) Flags(4) Orientation(16) Position(12) NumChildren(4)
                                   ParentIndex(4) Color(4)} = 52 B each
    SkeletalDepth(4)  LODModels ...  NameIndexMap: count + {Name(8) Index(4)} ...
Three things in it are file-specific and are fixed here, each found EXACTLY (the earlier version
scanned for any int that looked like an offset or a name and rewrote bone transforms and section
headers of a head mesh; crash on first render):
  * the Materials entries (source object indices) -> the given --materials paths in our file;
  * every FName (RefSkeleton records, NameIndexMap entries) -> re-indexed into our name table
    (names added first when missing);
  * bulk-data headers {flags, count, size, offset} whose offset is their own position + 16
    (RawPointIndices per LOD) -> rebased to where the copy sits.
Requires the tables-at-EOF layout (digijack_shadercache.py / upk_relayout.py) for name additions.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_fix_archetypes import Table  # noqa: E402
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402

BONE = 52


def layout(pkg, t):
    """Positions of the file-specific fields in a native block: (materials (pos, count), bone name positions,
    name-index-map name positions, bulk headers)."""
    nmat = struct.unpack_from("<i", t, 28)[0]
    q = 32 + 4 * nmat + 24
    nb = struct.unpack_from("<i", t, q)[0]
    q += 4
    bones = []
    for k in range(nb):
        ni, nn = struct.unpack_from("<ii", t, q)
        bones.append((q, pkg.name(ni), nn))
        q += BONE
    bone_set = {(pkg.name_index[nm], nn) for _, nm, nn in bones}
    # NameIndexMap: count == nb followed by nb {name, number, index} entries naming exactly the bones
    nim = []
    for p in range(q, len(t) - 4 - 12 * nb):        # not 4-aligned: u16/byte arrays precede it
        if struct.unpack_from("<i", t, p)[0] != nb:
            continue
        ok = True
        found = []
        for k in range(nb):
            ni, nn, idx = struct.unpack_from("<iii", t, p + 4 + 12 * k)
            if (ni, nn) not in bone_set or not 0 <= idx < nb:
                ok = False
                break
            found.append((p + 4 + 12 * k, pkg.name(ni), nn))
        if ok:
            nim = found
            break
    return (28, nmat), bones, nim


def bulk_headers(t, base):
    out = []
    for q in range(0, len(t) - 15):
        flags, cnt, size, off = struct.unpack_from("<IiiI", t, q)
        if off == base + q + 16 and cnt >= 0 and size >= 0 and flags < 0x1000 and size in (cnt, cnt * 2, cnt * 4):
            out.append((q, off))
    return out


def main(dst_path, src_path, mesh_path, materials, dry):
    src = Package(src_path)
    e_src, pe_src, t_src = trailer(src, mesh_path)
    (mpos, nmat), bones, nim = layout(src, t_src)
    bulk = bulk_headers(t_src, pe_src)
    print(f"{mesh_path}: native block {len(t_src)} B; {nmat} material(s); {len(bones)} bones {[nm for _, nm, _ in bones]}; "
          f"name-index map {'found' if nim else 'NOT found'}; bulk headers {[(q, off) for q, off in bulk]}")
    if dry:
        return
    tb = Table(open(dst_path, "rb").read())
    for _, nm, _ in bones:
        tb.ensure_name(nm)
    tb.write_header()
    open(dst_path, "wb").write(bytes(tb.t))
    dst = Package(dst_path)
    e_dst, pe_dst, t_dst = trailer(dst, mesh_path)
    assert t_dst == t_src, "the copy's native block should still be the source's bytes"
    block = bytearray(t_dst)
    for k, path in enumerate(materials[:nmat]):
        j = dst.find_export(path)
        if j is not None:
            ref = j + 1
        else:
            # an engine material the mesh imports (WillowEngineMaterials.Mati_DefaultMaterial on a placeholder
            # head, Wilhelm port 2026-10-03)
            i = dst.find_import(path)
            if i is None:
                raise SystemExit(f"{path}: not an export or import of {dst_path}")
            ref = -(i + 1)
        struct.pack_into("<i", block, mpos + 4 + 4 * k, ref)
        print(f"  material {k} -> {path} (#{ref})")
    for pos, nm, nn in bones + nim:
        struct.pack_into("<ii", block, pos, dst.name_index[nm], nn)
    print(f"  {len(bones)} bone names + {len(nim)} name-index-map names re-indexed")
    for q, off in bulk:
        struct.pack_into("<I", block, q + 12, pe_dst + q + 16)
        print(f"  bulk header at tail+{q}: {off} -> {pe_dst + q + 16}")
    dst.buf[pe_dst:pe_dst + len(block)] = block
    open(dst_path, "wb").write(bytes(dst.buf))
    print(f"  patched in place; wrote {dst_path}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    materials = []
    for a in sys.argv[1:]:
        if a.startswith("--materials="):
            materials = a[len("--materials="):].split(",")
    main(args[0], args[1], args[2], materials, "--dry" in sys.argv)
