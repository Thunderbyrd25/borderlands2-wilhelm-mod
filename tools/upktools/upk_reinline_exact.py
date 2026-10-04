"""
Make every texture of one of our packages a byte-exact derivative of its original: the mips of a
TPS texture copied from the TPS package / its .tfc (inline, raw), the mips of a BL2 texture left as
BL2 stores them (streamed from BL2's own cache, or inline). What the texture looks like does not
change; what changes is that delta_make.py can then describe it as copies out of the player's
files instead of carrying a re-encoded picture (2026-09-17).

    python upk_reinline_exact.py <ours.upk> <out.upk> [--dry] [--sources <pkg.upk>[;<pkg.upk>...]]
                                 [--tps-tfc <dir>[;<dir>...]] [--only <leaf>[,<leaf>...]]

Sources are decompressed packages (or compressed: they are inflated in memory), searched in order
for a Texture2D of the same leaf name and size; a TPS source (path under BorderlandsPreSequel) is
copied inline, a BL2 source is mirrored (its mip table, its TextureFileCacheName). Textures with no
source, or whose mips already match, are left alone. The export is appended at EOF and re-pointed;
run digijack_shadercache.py / upk_relayout.py afterwards.
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upkinflate  # noqa: E402
from upk_dump_props import Pkg  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_reinline_from_tps import parse_texture, set_int_tag  # noqa: E402

SEPARATE, LZO_FLAG, UNUSED = 0x01, 0x10, 0x20
TPS_ROOT = r"D:\Steam\steamapps\common\BorderlandsPreSequel"


class Src:
    def __init__(self, path):
        self.path = path
        raw = open(path, "rb").read()
        if struct.unpack_from("<I", raw, 0)[0] != upkinflate.TAG:
            raise SystemExit(f"{path}: not a package")
        data = upkinflate.inflate_package(raw)
        tmp = path + ".inflated.tmp"
        open(tmp, "wb").write(data)
        self.pkg = Pkg(tmp)
        os.remove(tmp)
        self.is_tps = os.path.normcase(os.path.abspath(path)).startswith(os.path.normcase(TPS_ROOT))
        self.textures = {}
        for i in range(len(self.pkg.exports)):
            if self.pkg.class_of(i + 1).endswith("Texture2D"):
                self.textures.setdefault(self.pkg.full_path(i + 1).split(".")[-1], []).append(i + 1)


def dims(mips):
    return (mips[0][5], mips[0][6]) if mips else None


def source_mips(src: Src, ti: int, tfc_dirs, cache):
    """[(payload or None, sx, sy)] of a source texture; None payload = a mip the cook stripped."""
    _, _, tfc, mips, _ = parse_texture(src.pkg, ti)
    out = []
    for flags, elems, sod, off, payload, sx, sy in mips:
        if elems == 0 and flags & UNUSED:
            out.append((None, sx, sy))
            continue
        if payload is None:
            if tfc not in cache:
                for tdir in tfc_dirs:
                    cand = os.path.join(tdir, tfc + ".tfc")
                    if os.path.isfile(cand):
                        cache[tfc] = open(cand, "rb")
                        break
                else:
                    raise LookupError(f"{tfc}.tfc not in {tfc_dirs}")
            fh = cache[tfc]
            fh.seek(off)
            raw = fh.read(sod)
            payload = upkinflate.inflate_chunk(raw, 0)[0] if flags & LZO_FLAG else raw
        elif flags & LZO_FLAG:
            payload = upkinflate.inflate_chunk(payload, 0)[0]
        if len(payload) != elems:
            raise ValueError(f"mip {sx}x{sy}: {len(payload)} B, expected {elems}")
        out.append((payload, sx, sy))
    return out


def rebuild_inline(props, guid, trailer, mips, names, new_off):
    """Export data with every mip inline and raw; cook-stripped top mips dropped and the size fixed."""
    props = bytearray(props)
    stripped = 0
    while mips and mips[0][0] is None:
        mips = mips[1:]
        stripped += 1
    if stripped:
        sx0, sy0 = mips[0][1], mips[0][2]
        set_int_tag(props, names, "SizeX", lambda v: sx0)
        set_int_tag(props, names, "SizeY", lambda v: sy0)
        set_int_tag(props, names, "OriginalSizeX", lambda v: sx0)
        set_int_tag(props, names, "OriginalSizeY", lambda v: sy0)
        set_int_tag(props, names, "LODBias", lambda v: max(0, v - stripped))
        set_int_tag(props, names, "MipTailBaseIdx", lambda v: max(0, v - stripped))
    blob = bytearray(props) + guid + struct.pack("<i", len(mips))
    for payload, sx, sy in mips:
        if payload is None:
            blob += struct.pack("<IiiI", 0x21, 0, 0, 0xFFFFFFFF) + struct.pack("<ii", sx, sy)
            continue
        header_pos = new_off + len(blob)
        blob += struct.pack("<IiiI", 0, len(payload), len(payload), header_pos + 16) + payload + struct.pack("<ii", sx, sy)
    blob += trailer
    return bytes(blob), stripped


def rebuild_mirrored(ours: Pkg, props, guid, trailer, src: Src, ti: int, new_off):
    """Export data with the BL2 source's mip table: streamed entries as they are, inline payloads
    copied, and its TextureFileCacheName put back (the name must exist in our table)."""
    _, _, tfc, mips, _ = parse_texture(src.pkg, ti)
    props = bytearray(props)
    if tfc is not None:
        if tfc not in ours.names:
            raise LookupError(f"name {tfc} missing from our name table (upk_add_names.py first)")
        # insert TextureFileCacheName before the closing None: NameProperty, 8 bytes
        tag = struct.pack("<ii", ours.names.index("TextureFileCacheName"), 0) + struct.pack("<ii", ours.names.index("NameProperty"), 0)
        tag += struct.pack("<ii", 8, 0) + struct.pack("<ii", ours.names.index(tfc), 0)
        props = props[:-8] + tag + props[-8:]
    blob = bytearray(props) + guid + struct.pack("<i", len(mips))
    for flags, elems, sod, off, payload, sx, sy in mips:
        if payload is None:
            blob += struct.pack("<IiiI", flags, elems, sod, off) + struct.pack("<ii", sx, sy)
        else:
            header_pos = new_off + len(blob)
            blob += struct.pack("<IiiI", flags, elems, sod, header_pos + 16) + payload + struct.pack("<ii", sx, sy)
    blob += trailer
    return bytes(blob)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--sources", default="")
    ap.add_argument("--tps-tfc", default="")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    sources = [Src(p) for p in args.sources.split(";") if p]
    tfc_dirs = [d for d in args.tps_tfc.split(";") if d]
    only = set(x for x in args.only.split(",") if x)
    ours = Pkg(args.src)
    data = bytearray(ours.t)
    cache = {}
    changed = 0
    for i in range(1, len(ours.exports) + 1):
        if not ours.class_of(i).endswith("Texture2D"):
            continue
        path = ours.full_path(i)
        leaf = path.split(".")[-1]
        if only and leaf not in only:
            continue
        props, guid, our_tfc, our_mips, trailer = parse_texture(ours, i)
        inline = sum(len(m[4]) for m in our_mips if m[4] is not None)
        hit = None
        for s in sources:
            for ti in s.textures.get(leaf, []):
                _, _, _, smips, _ = parse_texture(s.pkg, ti)
                if dims(smips) == dims(our_mips):
                    hit = (s, ti)
                    break
            if hit:
                break
        if hit is None:
            print(f"  {path}: {inline} B inline, no source")
            continue
        s, ti = hit
        note = f"{'TPS' if s.is_tps else 'BL2'} {os.path.basename(s.path)}"
        new_off = len(data)
        _, _, s_tfc, smips, _ = parse_texture(s.pkg, ti)
        if our_tfc is not None:
            # ours streams from a cache of its own (CharTextures_doppelganger is TPS's quince cache renamed):
            # the same streamed entries as the source means the same bytes, whatever the cache is called
            streamed_same = (len(smips) == len(our_mips) and all(
                (a[0], a[1], a[2], a[3] if a[4] is None else 0, a[4]) == (b[0], b[1], b[2], b[3] if b[4] is None else 0, b[4]) for a, b in zip(our_mips, smips)))
            if streamed_same:
                print(f"  {path}: already exact, streamed from {our_tfc} as {note} streams from {s_tfc}")
                continue
        if s.is_tps:
            try:
                mips = source_mips(s, ti, tfc_dirs, cache)
            except (LookupError, ValueError) as e:
                print(f"  {path}: source {note}: {e}")
                continue
            live = [m for m in mips if m[0] is not None]
            ours_live = [m[4] for m in our_mips if m[4] is not None]
            if len(ours_live) == len(live) and all(a == b[0] for a, b in zip(ours_live, live)) and our_tfc is None:
                print(f"  {path}: already exact ({note})")
                continue
            blob, stripped = rebuild_inline(props, guid, trailer, mips, ours.names, new_off)
            what = f"inline from {note}" + (f", {stripped} cook-stripped top mip(s) dropped" if stripped else "")
        else:
            same = (our_tfc == s_tfc and len(smips) == len(our_mips)
                    and all((a[0], a[1], a[2], a[3] if a[4] is None else 0, a[4]) == (b[0], b[1], b[2], b[3] if b[4] is None else 0, b[4]) for a, b in zip(our_mips, smips)))
            if same:
                print(f"  {path}: already mirrors {note}")
                continue
            try:
                blob = rebuild_mirrored(ours, props, guid, trailer, s, ti, new_off)
            except LookupError as e:
                print(f"  {path}: {e}")
                continue
            what = f"mirrors {note} (tfc {s_tfc})"
        print(f"  {path}: {what}, {len(blob)} B (was {inline} B inline{f', streamed from {our_tfc}' if our_tfc else ''})")
        if not args.dry:
            data += blob
            pos = entry_positions(data)[i - 1]
            struct.pack_into("<ii", data, pos + 32, len(blob), new_off)
        changed += 1
    if not args.dry:
        open(args.dst, "wb").write(bytes(data))
    print(f"{changed} texture(s) {'would change' if args.dry else 'rewritten'}; {'(dry)' if args.dry else 'wrote ' + args.dst}")


if __name__ == "__main__":
    main()
