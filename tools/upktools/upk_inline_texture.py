"""
Make every mip of a Texture2D export inline (in-package) instead of streamed
from a .tfc.

Why: textures imported from TPS keep their TextureFileCacheName/offsets, which
point into TPS's CharTextures*.tfc. BL2 has a CharTextures.tfc of its own with
different contents, so a streamed mip comes back as garbage (or the DLC-named
TFC is simply missing). Small mips are already inline; the top ones are
re-encoded here from a umodel PNG export of the same texture.

BL2 Texture2D trailer (after the tagged properties):
    Guid(16) NumMips
    per mip: BulkDataFlags SavedElementCount SavedSizeOnDisk SavedOffsetInFile
             [payload if inline]  SizeX SizeY
    Guid(16) TextureFileCacheGuid(16) int32 0
The new export data is appended at EOF and the export entry re-pointed in
place, exactly like the shader-cache refresh; the old data becomes dead bytes.

Usage:  python upk_inline_texture.py <streaming.upk> <texture path> <png> [--fix] [--repaint]

--repaint re-encodes every mip from the PNG, inline ones included (used to paint
Jack's skill icons into the Gaige icon textures whose names the icon SWFs ask for).
"""
import os
import struct
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dds_write import encode_level  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402

BULKDATA_STORE_IN_SEPARATE_FILE = 0x01


def main(path, tex_path, png, fix, repaint=False):
    p = Package(path)
    d = p.buf
    # class-filtered lookup: a Gearbox icon SwfMovie and its packed Texture2D share one path
    from upk_dump_props import Pkg as _Pkg
    j = _Pkg(path).find(tex_path, "Texture2D") - 1
    e = p.exports[j]

    def name(at):
        return p.name(struct.unpack_from("<i", d, at)[0])

    pos, end = e["off"] + 4, e["off"] + e["size"]
    fmt = None
    while pos < end:
        n = name(pos)
        pos += 8
        if n == "None":
            break
        typ = name(pos)
        pos += 8
        size, idx = struct.unpack_from("<ii", d, pos)
        pos += 8
        if typ in ("StructProperty", "ByteProperty"):
            pos += 8
        if n == "Format":
            fmt = name(pos)
        pos += 1 if typ == "BoolProperty" else size
    # Property block, minus the TextureFileCacheName tag: with every mip
    # inline the texture must look exactly like a UPK Explorer inline import
    # (DigiJack_Chunks), which carries no TFC name; the streamer takes the
    # TFC path from the texture-level name, not from the per-mip flags.
    # FirstResourceMemMip (index of the first non-streamed mip) becomes 0.
    props = bytearray(d[e["off"]:e["off"] + 4])
    q0 = e["off"] + 4
    while q0 < pos:
        tag_start = q0
        n = name(q0)
        q0 += 8
        if n == "None":
            props += d[tag_start:q0]
            break
        typ = name(q0)
        q0 += 8
        size, idx = struct.unpack_from("<ii", d, q0)
        q0 += 8
        if typ in ("StructProperty", "ByteProperty"):
            q0 += 8
        val_at = q0
        q0 += 1 if typ == "BoolProperty" else size
        if n == "TextureFileCacheName":
            print(f"   dropping TextureFileCacheName = {name(val_at)}")
            continue
        chunk = bytearray(d[tag_start:q0])
        if n == "FirstResourceMemMip" and typ == "IntProperty":
            struct.pack_into("<i", chunk, val_at - tag_start, 0)
            print("   FirstResourceMemMip -> 0")
        props += chunk
    props = bytes(props)
    guid = bytes(d[pos:pos + 16])
    q = pos + 16
    count = struct.unpack_from("<i", d, q)[0]
    q += 4
    mips = []
    for _ in range(count):
        flags, elems, sod, off = struct.unpack_from("<IiiI", d, q)
        q += 16
        payload = None
        if not flags & BULKDATA_STORE_IN_SEPARATE_FILE:
            payload = bytes(d[q:q + sod])
            q += sod
        sx, sy = struct.unpack_from("<ii", d, q)
        q += 8
        mips.append({"flags": flags, "elems": elems, "sod": sod, "off": off, "payload": payload, "sx": sx, "sy": sy})
    tail = bytes(d[q:end])
    assert len(tail) == 36, f"unexpected tail length {len(tail)}"
    dxt = {"PF_DXT1": "DXT1", "PF_DXT5": "DXT5"}.get(fmt)
    print(f"{tex_path}: {fmt}, {count} mips, {sum(1 for m in mips if m['payload'] is None)} streamed")

    img = Image.open(png).convert("RGBA")
    for m in mips:
        if m["payload"] is not None and not repaint:
            print(f"   {m['sx']}x{m['sy']}: inline, kept ({m['sod']} B)")
            continue
        was = "inline" if m["payload"] is not None else "streamed"
        if dxt is None:
            sys.exit(f"cannot re-encode {fmt}")
        level = img.resize((m["sx"], m["sy"]), Image.LANCZOS) if img.size != (m["sx"], m["sy"]) else img
        data = encode_level(level, dxt)
        expect = max(1, m["sx"] // 4) * max(1, m["sy"] // 4) * (8 if dxt == "DXT1" else 16)
        # a streamed mip the source never shipped (SavedElementCount 0: TPS cooked the top mips of
        # HJBDClassMod_Nrm away) is filled from the PNG like any other
        assert len(data) == expect and m["elems"] in (0, expect), (len(data), expect, m["elems"])
        m.update({"flags": 0, "sod": len(data), "elems": len(data), "payload": data})
        print(f"   {m['sx']}x{m['sy']}: {was} -> re-encoded {dxt} inline ({len(data)} B)")

    # rebuild at EOF
    new_off = len(d)
    out = bytearray(props) + guid + struct.pack("<i", count)
    for m in mips:
        payload_at = new_off + len(out) + 16
        out += struct.pack("<IiiI", m["flags"], m["elems"], m["sod"], payload_at)
        out += m["payload"]
        out += struct.pack("<ii", m["sx"], m["sy"])
    out += tail
    print(f"   new export data: {len(out)} B at {new_off} (was {e['size']} B at {e['off']})")
    if fix:
        d += out
        struct.pack_into("<ii", d, e["entry_pos"] + 32, len(out), new_off)
        open(path, "wb").write(bytes(d))
        print("wrote", path)
    else:
        print("dry run; add --fix to write")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], "--fix" in sys.argv, "--repaint" in sys.argv)
