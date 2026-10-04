"""
Make every mip of a copied Texture2D inline, taking the streamed ones straight from the texture
file cache it names (a TPS .tfc the release cannot ship: the base game's Textures.tfc /
CharTextures.tfc, or the DLC's Textures_quince.tfc).

    python upk_inline_from_tfc.py <ours.upk> <out.upk> <texture path> <tfc dir> [<tfc dir> ...]

A streamed mip's bulk header points into <TextureFileCacheName>.tfc at SavedOffsetInFile with
SavedSizeOnDisk bytes; with BULKDATA_SerializeCompressedLZO (0x10) that is an FCompressedChunk
(tag, block size, compressed, uncompressed; per-block sizes; LZO blocks), otherwise raw. The export is
rewritten with all mips inline (flags 0, TextureFileCacheName dropped, FirstResourceMemMip 0), appended
at EOF with the entry re-pointed, like upk_inline_texture.py. Written 2026-09-16 for the eleven
Jack-only decal/pattern textures of his skins.
"""
import os
import struct
import sys

import lzo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402

TAG = 0x9E2A83C1
SEPARATE, LZO_FLAG = 0x01, 0x10


def inflate(chunk: bytes, expected: int) -> bytes:
    tag, bsz, csum, usum = struct.unpack_from("<IIII", chunk, 0)
    if tag != TAG:
        raise SystemExit(f"bad chunk tag {tag:#x}")
    nblk = (usum + bsz - 1) // bsz
    q = 16 + 8 * nblk
    out = bytearray()
    for k in range(nblk):
        bcs, bus = struct.unpack_from("<II", chunk, 16 + 8 * k)
        out += lzo.decompress(bytes(chunk[q:q + bcs]), False, bus)
        q += bcs
    if len(out) != expected:
        raise SystemExit(f"inflated {len(out)} B, expected {expected}")
    return bytes(out)


def main(src, dst, tex_path, tfc_dirs):
    p = Package(src)
    d = p.buf
    j = Pkg(src).find(tex_path, "Texture2D") - 1
    e = p.exports[j]

    def name(at):
        return p.name(struct.unpack_from("<i", d, at)[0])

    # tagged block: keep everything but TextureFileCacheName; FirstResourceMemMip -> 0
    props = bytearray(d[e["off"]:e["off"] + 4])
    q = e["off"] + 4
    tfc = None
    while True:
        tag_start = q
        n = name(q)
        q += 8
        if n == "None":
            props += d[tag_start:q]
            break
        typ = name(q)
        q += 8
        size, idx = struct.unpack_from("<ii", d, q)
        q += 8
        if typ in ("StructProperty", "ByteProperty"):
            q += 8
        val_at = q
        q += 1 if typ == "BoolProperty" else size
        if n == "TextureFileCacheName":
            tfc = name(val_at)
            continue
        chunk = bytearray(d[tag_start:q])
        if n == "FirstResourceMemMip" and typ == "IntProperty":
            struct.pack_into("<i", chunk, val_at - tag_start, 0)
        props += chunk
    guid = bytes(d[q:q + 16])
    q += 16
    count = struct.unpack_from("<i", d, q)[0]
    q += 4
    tfc_data = None
    if tfc:
        for tdir in tfc_dirs:
            cand = os.path.join(tdir, tfc + ".tfc")
            if os.path.isfile(cand):
                tfc_data = open(cand, "rb")
                break
    mips = []
    for k in range(count):
        flags, elems, sod, off = struct.unpack_from("<IiiI", d, q)
        q += 16
        if flags & SEPARATE:
            if tfc_data is None:
                raise SystemExit(f"{tex_path}: mip {k} streams from {tfc}.tfc, not found in {tfc_dirs}")
            tfc_data.seek(off)
            raw = tfc_data.read(sod)
            payload = inflate(raw, elems) if flags & LZO_FLAG else raw
            src_kind = "tfc"
        else:
            payload = bytes(d[q:q + sod])
            if flags & LZO_FLAG:
                payload = inflate(payload, elems)
            q += sod
            src_kind = "inline"
        sx, sy = struct.unpack_from("<ii", d, q)
        q += 8
        mips.append((payload, sx, sy, src_kind))
    tail = bytes(d[q:e["off"] + e["size"]])
    # rebuild
    blob = bytearray(props) + guid + struct.pack("<i", len(mips))
    new_off = len(d)
    for payload, sx, sy, _ in mips:
        header_pos = new_off + len(blob)
        blob += struct.pack("<IiiI", 0, len(payload), len(payload), header_pos + 16) + payload + struct.pack("<ii", sx, sy)
    blob += tail
    data = bytearray(d) + blob
    pos = entry_positions(data)[j]
    struct.pack_into("<ii", data, pos + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{tex_path}: {len(mips)} mips inline ({sum(1 for m in mips if m[3] == 'tfc')} from {tfc}.tfc), {len(blob)} B; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
