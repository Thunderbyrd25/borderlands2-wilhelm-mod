"""
Replace a texture's mips with byte-exact copies of the TPS original's, so the release can describe
them as copies out of the player's TPS files (delta_make.py) instead of carrying re-encoded ones.

    python upk_reinline_from_tps.py <ours.upk> <out.upk> <tps package.upk (decompressed)> <tfc dir>[;<tfc dir>...]
                                     <our texture path>=<tps texture path> [...]

Until v88 Jack's body / head / arms / class-mod / wrist-laser textures (and a few FX sheets) were
inlined from umodel PNG exports through a DXT re-encoder: visually the same, byte for byte not. Here
every mip comes from the TPS export itself (inline mips) or from the .tfc it names (streamed mips,
inflated), stored inline and raw the way the v58+ inlines are: our tagged block (no
TextureFileCacheName, FirstResourceMemMip 0), the TPS mip list, our trailer. The export is appended
at EOF and its entry re-pointed; run digijack_shadercache.py afterwards.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upkinflate  # noqa: E402
from upk_dump_props import Pkg  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402

SEPARATE, LZO_FLAG = 0x01, 0x10


def parse_texture(k: Pkg, i: int):
    """(props without TextureFileCacheName and with FirstResourceMemMip 0, guid, tfc name,
    [(flags, elems, sod, off, inline payload or None, sx, sy)], trailer)."""
    cls, sup, outer, name, size, off = k.exports[i - 1]
    d = k.t
    props = bytearray(d[off:off + 4])
    q = off + 4
    tfc = None
    while True:
        tag_start = q
        n = k.names[struct.unpack_from("<i", d, q)[0]]
        q += 8
        if n == "None":
            props += d[tag_start:q]
            break
        typ = k.names[struct.unpack_from("<i", d, q)[0]]
        q += 8
        sz, idx = struct.unpack_from("<ii", d, q)
        q += 8
        if typ in ("StructProperty", "ByteProperty"):
            q += 8
        val = q
        q += 1 if typ == "BoolProperty" else sz
        if n == "TextureFileCacheName":
            tfc = k.names[struct.unpack_from("<i", d, val)[0]]
            continue
        chunk = bytearray(d[tag_start:q])
        if n == "FirstResourceMemMip" and typ == "IntProperty":
            struct.pack_into("<i", chunk, val - tag_start, 0)
        props += chunk
    guid = bytes(d[q:q + 16])
    q += 16
    count = struct.unpack_from("<i", d, q)[0]
    q += 4
    mips = []
    for m in range(count):
        flags, elems, sod, off2 = struct.unpack_from("<IiiI", d, q)
        q += 16
        payload = None
        if not flags & SEPARATE:
            payload = bytes(d[q:q + sod])
            q += sod
        sx, sy = struct.unpack_from("<ii", d, q)
        q += 8
        mips.append((flags, elems, sod, off2, payload, sx, sy))
    trailer = bytes(d[q:off + size])
    return bytes(props), guid, tfc, mips, trailer


def tps_mips(tps: Pkg, ti: int, tfc_dirs, cache):
    """Every mip of the TPS texture as raw bytes, in order, with (sx, sy)."""
    _, _, tfc, mips, _ = parse_texture(tps, ti)
    out = []
    for flags, elems, sod, off, payload, sx, sy in mips:
        if elems == 0 and flags & 0x20:
            continue                                # a mip the cook stripped (BULKDATA_Unused): the texture shrinks to what exists
        if payload is None:
            if tfc not in cache:
                for tdir in tfc_dirs:
                    cand = os.path.join(tdir, tfc + ".tfc")
                    if os.path.isfile(cand):
                        cache[tfc] = open(cand, "rb")
                        break
                else:
                    raise SystemExit(f"{tfc}.tfc not found in {tfc_dirs}")
            fh = cache[tfc]
            fh.seek(off)
            raw = fh.read(sod)
            payload = upkinflate.inflate_chunk(raw, 0)[0] if flags & LZO_FLAG else raw
        elif flags & LZO_FLAG:
            payload = upkinflate.inflate_chunk(payload, 0)[0]
        if len(payload) != elems:
            raise SystemExit(f"mip {sx}x{sy}: {len(payload)} B, expected {elems}")
        out.append((payload, sx, sy))
    return out


def set_int_tag(props: bytearray, names, tag: str, fn) -> bool:
    """Rewrite one IntProperty in a tagged block (same size); fn maps the old value to the new."""
    q = 4
    while True:
        n = names[struct.unpack_from("<i", props, q)[0]]
        if n == "None":
            return False
        typ = names[struct.unpack_from("<i", props, q + 8)[0]]
        sz = struct.unpack_from("<i", props, q + 16)[0]
        val = q + 24 + (8 if typ in ("StructProperty", "ByteProperty") else 0)
        if n == tag and typ == "IntProperty":
            struct.pack_into("<i", props, val, fn(struct.unpack_from("<i", props, val)[0]))
            return True
        q = val + (1 if typ == "BoolProperty" else sz)


def main(src, dst, tps_path, tfc_dirs, pairs):
    p = Package(src)
    data = bytearray(p.buf)
    ours = Pkg(src)
    tps = Pkg(tps_path)
    cache = {}
    for pair in pairs:
        our_path, tps_tex = pair.split("=")
        j = ours.find(our_path, "Texture2D")
        ti = tps.find(tps_tex, "Texture2D")
        props, guid, _, our_mips, trailer = parse_texture(ours, j)
        _, _, _, all_tps, _ = parse_texture(tps, ti)
        mips = tps_mips(tps, ti, tfc_dirs, cache)
        stripped = len(all_tps) - len(mips)
        props = bytearray(props)
        if stripped:
            # TPS never cooked the top mips (LODBias skips them anyway): declare the texture at the size
            # that exists, with the bias reduced by as many steps and the mip tail index moved along
            sx0, sy0 = mips[0][1], mips[0][2]
            set_int_tag(props, ours.names, "SizeX", lambda v: sx0)
            set_int_tag(props, ours.names, "SizeY", lambda v: sy0)
            set_int_tag(props, ours.names, "OriginalSizeX", lambda v: sx0)
            set_int_tag(props, ours.names, "OriginalSizeY", lambda v: sy0)
            set_int_tag(props, ours.names, "LODBias", lambda v: max(0, v - stripped))
            set_int_tag(props, ours.names, "MipTailBaseIdx", lambda v: max(0, v - stripped))
        same = [m[4] == n[0] for m, n in zip(our_mips[stripped:], mips) if m[4] is not None]
        blob = bytearray(props) + guid + struct.pack("<i", len(mips))
        new_off = len(data)
        for payload, sx, sy in mips:
            header_pos = new_off + len(blob)
            blob += struct.pack("<IiiI", 0, len(payload), len(payload), header_pos + 16) + payload + struct.pack("<ii", sx, sy)
        blob += trailer
        data += blob
        pos = entry_positions(data)[j - 1]
        struct.pack_into("<ii", data, pos + 32, len(blob), new_off)
        print(f"  {our_path}: {len(mips)} mips from {tps_tex} ({sum(same)}/{len(same)} of ours were already exact"
              f"{f', {stripped} top mip(s) the TPS cook stripped dropped, now {mips[0][1]}x{mips[0][2]}' if stripped else ''}), {len(blob)} B")
    open(dst, "wb").write(bytes(data))
    print(f"wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4].split(";"), sys.argv[5:])
