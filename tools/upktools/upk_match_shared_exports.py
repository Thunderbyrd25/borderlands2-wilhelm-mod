"""
Make duplicated exports byte-identical to the package they were copied from.

    python upk_match_shared_exports.py <ours.upk> <original.upk> [--write]

The original usually ships LZO-compressed, so run upk_decompress.py on it first; ours is written
uncompressed by the asset build. Re-run this after any rebuild of the package, then delta_make.py.

A cooked seekfree package legitimately carries copies of content that lives in another package, and
the engine serves whichever loads first. That is harmless only while the copies agree. Ours did not:
Doppelganger_Startup_SF is built from Tulip_Startup, and 13 of the 674 exports the two share came
out different - Gaige's class-mod mesh and its six textures, her portrait, her icon and her HUD bar.
All of them are STREAMED art, and the difference is the bulk-data offset into the texture cache:

    MechromancerClassMod01_Dif   Tulip 450389 / 452461 / 452997    ours 450468 / 452540 / 453076

every one shifted +79. Whenever our copy won the load, the game read 79 bytes into the wrong place
in CharTextures_tulip and Gaige's class mods rendered black - for most players, but not on the
machine where Tulip_Startup happened to win (users, 2026-09-23).

Rather than stop shipping the duplicates (our copies of her class-mod DEFINITIONS reference the mesh
by index, so renaming or removing only moves the problem), this copies the original bytes over ours
so that whichever wins is the same. Only exports of the same class and identical size are touched;
anything that would need a resize is reported and left alone.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402


def key_map(pkg):
    out = {}
    for j in range(len(pkg.exports)):
        out.setdefault((pkg.obj_path(j + 1), pkg.class_of(j + 1)), []).append(j + 1)
    return out


def main(ours_path, orig_path, write):
    ours, orig = Pkg(ours_path), Pkg(orig_path)
    theirs = key_map(orig)
    data = bytearray(ours.t)
    fixed, skipped, same = [], [], 0
    for key, mine in key_map(ours).items():
        if key not in theirs or len(mine) != 1 or len(theirs[key]) != 1:
            continue
        j, i = mine[0], theirs[key][0]
        _c, _s, _o, _n, size_b, off_b = ours.exports[j - 1]
        _c, _s, _o, _n, size_a, off_a = orig.exports[i - 1]
        a = orig.t[off_a:off_a + size_a]
        b = ours.t[off_b:off_b + size_b]
        if a == b:
            same += 1
            continue
        if size_a != size_b:
            skipped.append(f"{key[0]} [{key[1].split('.')[-1]}] {size_b} vs {size_a} bytes")
            continue
        data[off_b:off_b + size_b] = a
        fixed.append(f"{key[0]} [{key[1].split('.')[-1]}]")
    print(f"{same} shared export(s) already identical")
    for f in fixed:
        print(f"  matched  {f}")
    for s in skipped:
        print(f"  SKIPPED  {s}")
    if write and fixed:
        open(ours_path, "wb").write(bytes(data))
        print(f"wrote {ours_path}")
    elif not write:
        print("(dry run; pass --write to apply)")
    return len(skipped)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], "--write" in sys.argv))
