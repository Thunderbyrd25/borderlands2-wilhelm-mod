"""
Verify (and repair) every AnimSequence in the streaming package against its
pristine source.

Why: four Anim_1st_Person sequences in the streaming file (pistol
Reload_BanditMade, rocket-launcher Jump_Idle, shotgun Sight_Walk_F and
Reload_Torgue) had 7-49 bytes of their compressed key streams overwritten by
some tool pass (8-byte runs like `00 40 00 00 85 02 15 00` on top of a
per-track header). A per-track header whose top nibble becomes 0 makes the
engine die with "0: unknown or unsupported animation compression format"
the first time that track is decoded; for the shotgun that was walking
while scoped. Animation data carries no offsets or object refs, so a
byte-exact match against the source is the correct state.

Sources: BL2 sequences come from the Mechromancer streaming file the mod
package was cloned from (decompressed), TPS ones from
Quince_Doppel_Streaming_SF (same AnimSet name + export name, the group was
renamed on import).

Usage:  python upk_repair_anims.py <streaming.upk> [--fix]
Repairs are in place (same length), so export offsets do not move.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES = [
    os.path.join(HERE, "..", "..", "extracted-assets", "decompressed", "GD_Tulip_Mechro_Streaming_SF.upk"),
    os.path.join(HERE, "..", "..", "extracted-assets", "decompressed_tps", "Quince_Doppel_Streaming_SF.upk"),
]


def split(p, e):
    """(tagged property bytes, native trailer bytes) of an export."""
    d = p.buf
    pos = e["off"] + 4
    while True:
        ni, nn = struct.unpack_from("<ii", d, pos)
        name = p.name(ni)
        pos += 8
        if name == "None":
            break
        ti, tn = struct.unpack_from("<ii", d, pos)
        typ = p.name(ti)
        pos += 8
        size, idx = struct.unpack_from("<ii", d, pos)
        pos += 8
        if typ in ("StructProperty", "ByteProperty"):
            pos += 8
        pos += 1 if typ == "BoolProperty" else size
    return pos, bytes(d[pos:e["off"] + e["size"]])


def key(p, j):
    parts = p.obj_path(j + 1).split(".")
    return (parts[-2], parts[-1])


def main(path, fix):
    dst = Package(path)
    sources = {}
    for src in SOURCES:
        if not os.path.exists(src):
            print("missing source", src)
            continue
        sp = Package(src)
        for j, e in enumerate(sp.exports):
            try:
                if sp.obj_path(e["class"]) == "Engine.AnimSequence":
                    sources.setdefault(key(sp, j), (sp, e))
            except Exception:
                pass
    same = bad = unmatched = 0
    for j, e in enumerate(dst.exports):
        try:
            if dst.obj_path(e["class"]) != "Engine.AnimSequence":
                continue
        except Exception:
            continue
        k = key(dst, j)
        if k not in sources:
            unmatched += 1
            continue
        sp, se = sources[k]
        pos, ta = split(dst, e)
        _, tb = split(sp, se)
        if ta == tb:
            same += 1
            continue
        bad += 1
        ndiff = sum(1 for i in range(min(len(ta), len(tb))) if ta[i] != tb[i]) + abs(len(ta) - len(tb))
        print(f"CORRUPT {dst.obj_path(j + 1)}: {ndiff} bytes differ (len {len(ta)} vs source {len(tb)})")
        if fix and len(ta) == len(tb):
            dst.buf[pos:pos + len(tb)] = tb
            print("   repaired in place")
    print(f"{same} sequences match their source, {bad} corrupt, {unmatched} without a source")
    if fix and bad:
        open(path, "wb").write(bytes(dst.buf))
        print("wrote", path)


if __name__ == "__main__":
    main(sys.argv[1], "--fix" in sys.argv)
