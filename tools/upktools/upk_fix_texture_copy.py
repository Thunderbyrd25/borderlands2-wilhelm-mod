"""
Finish a Texture2D that upk_copy_exports.py copied with its native block verbatim.

    python upk_fix_texture_copy.py <ours.upk> <source.upk> <texture path> [<texture path> ...]

A cooked Texture2D's native block (UTexture::SourceArt bulk header, then the mip table; per mip
BulkDataFlags / SavedElementCount / SavedSizeOnDisk / SavedOffsetInFile [payload] SizeX SizeY; then
36 bytes of tail) stores the ABSOLUTE FILE OFFSET of every inline payload; a mip streamed from a
.tfc keeps its offset into that file. The copy sits elsewhere in our file, so every in-file offset is
rebased by (our export offset - source export offset). The block is patched in place (same size).
The TFC name itself is a tagged NameProperty (upk_set_tag.py TextureFileCacheName <name>, after
upk_add_names.py). Written 2026-09-16 for Jack's head/skin customization packages.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402

BULKDATA_STORE_IN_SEPARATE_FILE = 0x01


def fix_one(dst: Package, src: Package, path: str) -> str:
    e_src, _, t_src = trailer(src, path)
    e_dst, props_end, t_dst = trailer(dst, path)
    if t_dst != t_src:
        raise SystemExit(f"{path}: the copy's native block differs from the source's")
    delta = e_dst["off"] - e_src["off"]
    lo, hi = e_src["off"], e_src["off"] + e_src["size"]
    block = bytearray(t_dst)
    fixed = []
    # SourceArt bulk header: flags, count, size, offset
    flags, cnt, sod, off = struct.unpack_from("<IiiI", block, 0)
    if lo <= off <= hi:
        struct.pack_into("<I", block, 12, off + delta)
        fixed.append(f"SourceArt {off}->{off + delta}")
    q = 16
    count = struct.unpack_from("<i", block, q)[0]
    q += 4
    inline = streamed = 0
    for k in range(count):
        flags, elems, sod, off = struct.unpack_from("<IiiI", block, q)
        if not flags & BULKDATA_STORE_IN_SEPARATE_FILE:
            inline += 1
            if lo <= off <= hi:
                struct.pack_into("<I", block, q + 12, off + delta)
                fixed.append(f"mip{k} {off}->{off + delta}")
            q += 16 + sod
        else:
            streamed += 1
            q += 16
        q += 8
    dst.buf[props_end:props_end + len(block)] = block
    return f"{path}: {count} mips ({streamed} streamed, {inline} inline); rebased {len(fixed)} offset(s) by {delta:+d}"


def main(dst_path: str, src_path: str, paths) -> None:
    dst, src = Package(dst_path), Package(src_path)
    for p in paths:
        print(fix_one(dst, src, p))
    open(dst_path, "wb").write(bytes(dst.buf))
    print(f"patched in place; wrote {dst_path}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
