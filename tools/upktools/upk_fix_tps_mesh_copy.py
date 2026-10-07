"""
Finish a TPS StaticMesh that upk_copy_exports.py copied with its native data verbatim.

    python upk_fix_tps_mesh_copy.py <streaming.upk> <tps_source.upk> <mesh path> [<material export path | None>]

upk_copy_exports remaps the tagged block only; a StaticMesh's native block still carries
(measured on Doppel_Money_Smesh, 2026-09-14, and the UPK Explorer imports of the digistruct
cubes / wrist lasers):
  * one ABSOLUTE FILE OFFSET (a cooked-away lazy array's end marker, ~tail+104) -> rebased,
  * the element material object index (TPS's) -> the given export path (or None),
  * TPS's 8-byte packed positions (flags + box + int16 xyzw) -> 12-byte floats,
  * one BYTE short before the LightingGuid -> inserted.
With --bl2 (a mesh copied from a BL2 package: BL2's layout already) only the offset and the
materials are fixed, and material "same" maps every source material to our export of the same path
(None when we have none); the Saint shield's Probe_Shield_Mesh_Plane crashed the package load
unfixed (2026-10-07).
The rewritten export data is appended at EOF and the entry re-pointed (run
digijack_shadercache.py afterwards so the tables sit at EOF again).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402
from upk_fix_packed_mesh import trailer, find_packed_buffer  # noqa: E402


def main(dst_path, src_path, mesh_path, material, bl2=False):
    dst, src = Package(dst_path), Package(src_path)
    e_dst, props_end, t = trailer(dst, mesh_path)
    e_src, _, t_src = trailer(src, mesh_path)
    assert t == t_src, "the copy's native block should still be the source's bytes"
    k = None if bl2 else find_packed_buffer(t)
    prefix = bytearray(t[:k] if k is not None else t)
    src_off, src_size = e_src["off"], e_src["size"]
    new_off = len(dst.buf)
    # 1. absolute offsets inside the source export -> same relative spot in the new data
    hits = []
    for p in range(0, len(prefix) - 3):
        v, = struct.unpack_from("<i", prefix, p)
        if src_off <= v <= src_off + src_size:
            hits.append((p, v))
    assert len(hits) == 1, f"expected one absolute offset in the prefix, found {hits}"
    p, v = hits[0]
    struct.pack_into("<i", prefix, p, new_off + (v - src_off))
    print(f"  rebased lazy-array offset at tail+{p}: {v} -> {new_off + (v - src_off)} (relative {v - src_off})")
    # 2. element material refs: the source material's export index -> ours
    mats = {}
    for j, e in enumerate(src.exports):
        if src.obj_path(e["class"]) in ("Engine.Material", "Engine.MaterialInstanceConstant"):
            mats[j + 1] = src.obj_path(j + 1)
    target = 0
    if material == "same":
        target = None
    elif material and material != "None":
        j = dst.find_export(material)
        assert j is not None, f"{material} not in {dst_path}"
        target = j + 1
    n = 0
    for p in range(0, len(prefix) - 3):
        v, = struct.unpack_from("<i", prefix, p)
        if v in mats and p != hits[0][0]:
            if target is None:
                j = dst.find_export(mats[v])
                to, to_name = (j + 1, mats[v]) if j is not None else (0, "None")
            else:
                to, to_name = target, material or "None"
            struct.pack_into("<i", prefix, p, to)
            print(f"  material ref at tail+{p}: {mats[v]} -> {to_name}")
            n += 1
    assert n >= 1 or bl2, "no element material reference found"   # a BL2 mesh's slot may be None (0)
    # 3. packed positions
    if k is None:
        body = bytes(prefix)
        rest = b""
        print("  positions are not packed")
    else:
        stride, count = struct.unpack_from("<ii", t, k)
        box = struct.unpack_from("<6f", t, k + 10)
        es, cnt2 = struct.unpack_from("<ii", t, k + 34)
        assert stride == 8 and es == 8 and cnt2 == count, (stride, es, cnt2, count)
        data = t[k + 42:k + 42 + 8 * count]
        rest = t[k + 42 + 8 * count:]
        cx, cy, cz, hx, hy, hz = box
        out = bytearray()
        for v_ in range(count):
            x, y, z, w = struct.unpack_from("<hhhh", data, 8 * v_)
            out += struct.pack("<fff", cx + hx * x / 32767.0, cy + hy * y / 32767.0, cz + hz * z / 32767.0)
        body = bytes(prefix) + struct.pack("<iiii", 12, count, 12, count) + bytes(out)
        print(f"  {count} packed vertices dequantised (origin {tuple(round(b, 2) for b in box[:3])}, extent {tuple(round(b, 2) for b in box[3:])})")
    if bl2:
        rest = b""
    # 4. the BL2 tail byte: int32 0, int32 0, BYTE 0, Guid(16), int32 version, TArray<float>[4], int32 1
    if bl2:
        pass
    elif len(rest) >= 52 and rest[-52:-44] == bytes(8) and rest[-4:] == bytes([1, 0, 0, 0]) and struct.unpack_from("<i", rest, len(rest) - 24)[0] == 4:
        rest = rest[:-44] + bytes(1) + rest[-44:]
        print("  inserted the missing tail byte before the LightingGuid")
    elif len(rest) >= 53 and rest[-53:-44] == bytes(9):
        print("  tail already has the BL2 byte")
    else:
        sys.exit(f"  !! unexpected tail: {rest[-56:].hex()}")
    new_data = bytes(dst.buf[e_dst["off"]:props_end]) + body + rest
    d = dst.buf
    assert len(d) == new_off
    d += new_data
    struct.pack_into("<ii", d, e_dst["entry_pos"] + 32, len(new_data), new_off)
    open(dst_path, "wb").write(bytes(d))
    print(f"  export {e_dst['size']} -> {len(new_data)} bytes at {new_off}; wrote {dst_path}")


if __name__ == "__main__":
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    pos = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(pos[0], pos[1], pos[2], pos[3] if len(pos) > 3 else None, bl2="--bl2" in flags)
