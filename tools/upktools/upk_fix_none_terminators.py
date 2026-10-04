"""
Repair tagged-property terminators an import left at the SOURCE file's "None"
name index.

    python upk_fix_none_terminators.py <ours.upk> <tps source.upk> <out.upk> [--dry]

Walks the top-level property tags of every export whose path exists in the
source file (4-byte NetIndex header, 8 bytes for components) and, where a tag
name reads as the source's None index instead of ours, rewrites it. That is the
"Serial size mismatch: Got 3889, Expected 16" on a 16-byte component: BL2 read
TPS's None index as a property name and ran off the end.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402


def walk_fix(pkg, idx, src_none, our_none, data):
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    p = off + hdr
    end = off + size
    fixed = 0
    while p + 8 <= end:
        ni = struct.unpack_from("<i", pkg.t, p)[0]
        if ni == src_none:
            struct.pack_into("<i", data, p, our_none)
            return fixed + 1
        if ni < 0 or ni >= len(pkg.names):
            return fixed          # not a tag list (native data); leave it
        if pkg.names[ni] == "None":
            return fixed
        ti = struct.unpack_from("<i", pkg.t, p + 8)[0]
        if ti < 0 or ti >= len(pkg.names) or not pkg.names[ti].endswith("Property"):
            return fixed
        ptype = pkg.names[ti]
        psize = struct.unpack_from("<i", pkg.t, p + 16)[0]
        q = p + 24
        if ptype in ("StructProperty", "ByteProperty"):
            q += 8
        q += 1 if ptype == "BoolProperty" else psize
        p = q
    return fixed


def main(src, tps_path, out, dry=False):
    ours, tps = Pkg(src), Pkg(tps_path)
    src_none, our_none = tps.names.index("None"), ours.names.index("None")
    tps_paths = {tps.obj_path(j + 1) for j in range(len(tps.exports))}
    data = bytearray(ours.t)
    total = 0
    hits = []
    for j in range(len(ours.exports)):
        path = ours.obj_path(j + 1)
        if path not in tps_paths or ours.class_of(j + 1) == "Class":
            continue
        n = walk_fix(ours, j + 1, src_none, our_none, data)
        if n:
            total += n
            hits.append(path)
    print(f"{total} terminator(s) repaired in {len(hits)} export(s)")
    for h in hits[:60]:
        print("   ", h)
    if not dry:
        open(out, "wb").write(bytes(data))
        print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], "--dry" in sys.argv)
