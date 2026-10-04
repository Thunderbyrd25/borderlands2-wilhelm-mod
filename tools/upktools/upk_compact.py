"""
Rewrite the streaming package without its dead bytes.

    python upk_compact.py <in.upk> <out.upk> [--dry]

Every append-only tool here (relayout, texture inlining, export copies, UPK Explorer saves) leaves
the previous data behind: v70 was 135 MB with 43 MB of live exports. This writes the header block,
then every export's data back to back in table order, then the name/import/export tables at EOF
(the layout digijack_shadercache.py produces; the depends map stays in the header block).

The only absolute file offsets that matter inside export data are inline bulk-data payloads;
texture mips in practice: the 16-byte header (flags, count, size, offset) ends with the payload's
absolute offset, which equals the header's own position + 16. An int32 equal to "its own address"
cannot be data by accident, so those are rebased and nothing else is touched. Measured 2026-09-15:
the cooked meshes' bulk arrays are empty (size 0) and the engine ignores their offsets; the
UPK-Explorer-imported digistruct cube has carried a stale one for weeks; every other in-range int32
(anim key streams, vertex buffers, a material) is data, identical in the TPS source at another file
position. The SeekFreeShaderCache blob's skip offsets are rebuilt by digijack_shadercache.py, which
must run afterwards. The rewrite is verified export by export before the file is written.
"""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package, CACHE_EXPORT_NAME, _generations_pos  # noqa: E402

# classes whose export data carries no absolute offsets beyond inline bulk headers (checked by
# the dead-byte survey of v70: definitions, graphs, particles, anims, materials, movies, ...)
def bulk_headers(data, base):
    """(offset-field position, payload size) for every inline bulk-data header in `data`, i.e. a
    16-byte (flags, count, sizeOnDisk, offset) whose offset is the absolute address right after it."""
    out = []
    p = 12
    n = len(data)
    while p + 4 <= n:
        v, = struct.unpack_from("<i", data, p)
        if v == base + p + 4:
            flags, count, size = struct.unpack_from("<iii", data, p - 12)
            if 0 <= size <= n - (p + 4) and count >= 0:
                out.append((p, size))
                p += 4 + size            # skip the payload
                continue
        p += 1
    return out


def main(src, dst, dry, force):
    pkg = Package(src)
    buf = pkg.buf
    header_end = pkg.header_size
    assert all(e["off"] >= header_end for e in pkg.exports), "an export's data sits inside the header block"
    live = sum(e["size"] for e in pkg.exports)
    print(f"{os.path.basename(src)}: {len(buf)} B, {len(pkg.exports)} exports, {live} B live, {len(buf) - live - header_end} B dead")
    cache_idx = pkg.find_export(CACHE_EXPORT_NAME)

    out = bytearray(buf[:header_end])
    new_raw = []
    rebased_in = []
    rebased = 0
    for j, (e, raw) in enumerate(zip(pkg.exports, pkg.export_raw)):
        data = bytearray(buf[e["off"]:e["off"] + e["size"]])
        new_off = len(out)
        cls = pkg.obj_path(e["class"]) if e["class"] else "Class"
        if j != cache_idx and e["size"] >= 16:
            heads = bulk_headers(data, e["off"])
            for p, size in heads:
                struct.pack_into("<i", data, p, new_off + p + 4)
                rebased += 1
            if heads:
                rebased_in.append((j, [p for p, _ in heads]))
        entry = bytearray(raw)
        struct.pack_into("<ii", entry, 32, e["size"], new_off)
        new_raw.append(bytes(entry))
        out += data
    # tables at EOF
    names = bytearray()
    for s_, fl in pkg.names:
        enc = s_.encode("latin-1") + bytes(1)
        names += struct.pack("<i", len(enc)) + enc + fl
    name_off = len(out); out += names
    import_off = len(out); out += b"".join(pkg.imports)
    export_off = len(out); out += b"".join(new_raw)
    depends_off = pkg.depends_off if pkg.summary_pos < pkg.depends_off < header_end else header_end - 4
    struct.pack_into("<IiiiIiII", out, pkg.summary_pos, pkg.flags, len(pkg.names), name_off, len(new_raw), export_off,
                     len(pkg.imports), import_off, depends_off)
    gen_pos = _generations_pos(pkg)
    gcount, = struct.unpack_from("<i", out, gen_pos)
    if 0 < gcount < 64:
        struct.pack_into("<ii", out, gen_pos + 4 + 12 * (gcount - 1), len(new_raw), len(pkg.names))
    print(f"compacted: {len(buf)} -> {len(out)} B ({rebased} bulk offsets rebased in {len(rebased_in)} exports); shader cache export #{cache_idx} left for digijack_shadercache.py to rebuild")
    # verify: every export's bytes identical to the original except at the rebased offset fields
    changed = dict(rebased_in)
    for j, (e, raw) in enumerate(zip(pkg.exports, new_raw)):
        size, off = struct.unpack_from("<ii", raw, 32)
        assert size == e["size"]
        a = bytes(buf[e["off"]:e["off"] + size])
        b = bytes(out[off:off + size])
        if a == b:
            continue
        diff = [k for k in range(0, size) if a[k] != b[k]]
        allowed = set()
        for p in changed.get(j, []):
            allowed.update(range(p, p + 4))
        if not set(diff) <= allowed:
            print(f"VERIFY FAILED: {pkg.obj_path(j + 1)} differs at {[k for k in diff if k not in allowed][:8]}")
            return 1
    print("verified: only bulk offset fields changed")
    if dry:
        return 0
    open(dst, "wb").write(bytes(out))
    print("wrote", dst)
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(main(args[0], args[1], "--dry" in sys.argv, False))
