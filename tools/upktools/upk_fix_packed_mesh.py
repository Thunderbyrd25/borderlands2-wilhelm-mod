"""
Repair a TPS StaticMesh that UPK Explorer copied with a packed position
buffer BL2 cannot read.

TPS cooks some static meshes with 8-byte packed positions: the LOD's position
vertex buffer is `Stride=8, NumVertices, uint16 flags(1), Box(min,max),
elemsize=8, count, data` where each vertex is 4 x int16 normalised to the
box (x, y, z, 32767). UPK Explorer drops the flags+box (26 bytes) when it
writes the BL2 layout but leaves the 8-byte data in place, and BL2's loader
(expecting 12-byte float positions) never comes back from it; the
"Searching for downloadable content" hang bisected on 2026-09-12.

Fix: read the box from the TPS source export, dequantise every vertex to
three floats, and rewrite the buffer as Stride=12 / elemsize=12. Everything
after the position buffer is byte-identical between source and import, so it
is kept. The new export data is appended at EOF and the entry re-pointed.

Usage:  python upk_fix_packed_mesh.py <streaming.upk> <tps_source.upk> <mesh path> [--fix]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402


def trailer(p, path):
    j = p.find_export(path)
    if j is None:
        sys.exit(f"{path} not in {p.path}")
    e = p.exports[j]
    d = p.buf
    pos = e["off"] + 4
    while True:
        n = p.name(struct.unpack_from("<i", d, pos)[0])
        pos += 8
        if n == "None":
            break
        typ = p.name(struct.unpack_from("<i", d, pos)[0])
        pos += 8
        size, idx = struct.unpack_from("<ii", d, pos)
        pos += 8
        if typ in ("StructProperty", "ByteProperty"):
            pos += 8
        pos += 1 if typ == "BoolProperty" else size
    return e, pos, bytes(d[pos:e["off"] + e["size"]])


def find_packed_buffer(t):
    """Offset of `Stride=8, NumVerts` in a trailer, or None."""
    for k in range(0, len(t) - 16, 1):
        stride, count = struct.unpack_from("<ii", t, k)
        if stride == 8 and 0 < count < 200000:
            return k
    return None


def main(dst_path, src_path, mesh_path, fix):
    dst, src = Package(dst_path), Package(src_path)
    e_dst, props_end, t_dst = trailer(dst, mesh_path)
    e_src, _, t_src = trailer(src, mesh_path)
    k = find_packed_buffer(t_src)
    assert k is not None, "no packed position buffer in the source"
    stride, count = struct.unpack_from("<ii", t_src, k)
    flags = struct.unpack_from("<H", t_src, k + 8)[0]
    box = struct.unpack_from("<6f", t_src, k + 10)
    es, cnt2 = struct.unpack_from("<ii", t_src, k + 34)
    assert es == 8 and cnt2 == count, (es, cnt2, count)
    data_src = t_src[k + 42:k + 42 + 8 * count]
    print(f"source: {count} packed vertices, flags={flags}, origin={box[:3]} extent={box[3:]}")
    # the import has the same prefix up to k, then elemsize/count/data with the 26 bytes gone
    # the prefix may legitimately differ where UPK Explorer rebased an absolute
    # file offset or remapped an object index (both 4-byte ints)
    diffs = [i for i in range(k) if t_dst[i] != t_src[i]]
    diff_words = sorted({i // 4 * 4 for i in diffs})
    print(f"prefix differs at {diff_words} (rebased offset / remapped refs)")
    assert len(diff_words) <= 4, "import prefix differs from the source in too many places"
    assert struct.unpack_from("<iiii", t_dst, k) == (8, count, 8, count), struct.unpack_from("<iiii", t_dst, k)
    data_dst = t_dst[k + 16:k + 16 + 8 * count]
    assert data_dst == data_src, "packed data differs between source and import"
    rest = t_dst[k + 16 + 8 * count:]
    assert rest == t_src[k + 42 + 8 * count:], "post-position data differs between source and import"
    # The 24 bytes are the mesh's FBoxSphereBounds Origin and BoxExtent (they
    # equal the bounds at the top of the trailer), NOT min/max corners: each
    # vertex is Origin + BoxExtent * (int16 / 32767). Decoding them as corners
    # halved the group's Y/Z and squashed the cards into needles (v5).
    cx, cy, cz = box[0], box[1], box[2]
    hx, hy, hz = box[3], box[4], box[5]
    out = bytearray()
    lo = [1e9] * 3
    hi = [-1e9] * 3
    for v in range(count):
        x, y, z, w = struct.unpack_from("<hhhh", data_src, 8 * v)
        px, py, pz = cx + hx * x / 32767.0, cy + hy * y / 32767.0, cz + hz * z / 32767.0
        for i, val in enumerate((px, py, pz)):
            lo[i] = min(lo[i], val)
            hi[i] = max(hi[i], val)
        out += struct.pack("<fff", px, py, pz)
    print(f"dequantised extent min={tuple(round(v, 2) for v in lo)} max={tuple(round(v, 2) for v in hi)}")
    # Second TPS-only difference, at the very end: BL2 serialises one extra
    # BYTE between the two trailing ints and the LightingGuid (every BL2 mesh
    # and the working laser import carry it; TPS's tail is one byte short and
    # BL2 then reads the guid / version / streaming factors misaligned;
    # the main-menu hang of build v3). Tail layout (BL2):
    #   int32 0, int32 0, BYTE 0, Guid(16), int32 version, TArray<float>[4],
    #   int32 1
    tail_expect = 4 + 4 + 1 + 16 + 4 + 4 + 16 + 4
    if len(rest) >= 52 and rest[-52:-44] == bytes(8) and rest[-4:] == bytes([1, 0, 0, 0]) and struct.unpack_from("<i", rest, len(rest) - 24)[0] == 4:
        rest = rest[:-44] + bytes(1) + rest[-44:]
        print("   inserted the missing tail byte before the LightingGuid")
    elif len(rest) >= tail_expect and rest[-53:-44] == bytes(9):
        print("   tail already has the BL2 byte")
    else:
        print(f"   !! unexpected tail: {rest[-56:].hex()}")
    new_trailer = t_dst[:k] + struct.pack("<iiii", 12, count, 12, count) + bytes(out) + rest
    new_data = bytes(dst.buf[e_dst["off"]:props_end]) + new_trailer
    print(f"trailer {len(t_dst)} -> {len(new_trailer)} bytes; export {e_dst['size']} -> {len(new_data)} bytes")
    if fix:
        d = dst.buf
        new_off = len(d)
        d += new_data
        struct.pack_into("<ii", d, e_dst["entry_pos"] + 32, len(new_data), new_off)
        open(dst_path, "wb").write(bytes(d))
        print("wrote", dst_path)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], "--fix" in sys.argv)
