"""
Repoint object references inside ONE export's tagged-property data, in place.

    python upk_set_objref.py <in.upk> <out.upk> <export path> <old ref path> <new ref path> [--expect N]

Every 4-byte object index equal to `old` found in the export's serialized
properties is replaced with `new` (same size, nothing moves, so shader-cache
offsets etc. stay valid). Refuses to write unless the number of replacements
matches --expect (default 1). Both refs may be exports or imports of the file.

First use: GD_Doppelganger_Streaming.WeaponHolds.WeaponHold_Mechro_Default's
third-person melee animation pointed at GD_Doppelganger_Streaming.Anims.WeaponAnim_Melee,
a hollowed-out special move (TPS's properties, none of the SMNotifies that hold
Behavior_MeleeAttack and the melee dialog trigger). TPS's own Jack hold uses the
shared GD_PlayerShared.Anims.WeaponAnim_Melee, which has them.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402


def resolve(pkg, path):
    for j in range(len(pkg.exports)):
        try:
            if pkg.obj_path(j + 1) == path:
                return j + 1
        except Exception:
            pass
    for k in range(len(pkg.imports)):
        try:
            if pkg.obj_path(-(k + 1)) == path:
                return -(k + 1)
        except Exception:
            pass
    raise SystemExit(f"not found in file: {path}")


def main(src, dst, export_path, old_path, new_path, expect=1):
    pkg = Package(src)
    buf = bytearray(pkg.buf)
    ej = resolve(pkg, export_path)
    if ej <= 0:
        raise SystemExit(f"{export_path} is not an export")
    old, new = resolve(pkg, old_path), resolve(pkg, new_path)
    e = pkg.exports[ej - 1]
    start, end = e["off"], e["off"] + e["size"]
    hits = []
    pat = struct.pack("<i", old)
    p = start
    while True:
        p = buf.find(pat, p, end)
        if p < 0:
            break
        hits.append(p)
        p += 4
    print(f"{export_path}: {len(hits)} reference(s) to {old_path} (index {old}) -> {new_path} (index {new})")
    if len(hits) != expect:
        raise SystemExit(f"expected {expect} replacement(s), refusing to write")
    for h in hits:
        struct.pack_into("<i", buf, h, new)
    open(dst, "wb").write(buf)
    print("wrote", dst)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    expect = 1
    if "--expect" in sys.argv:
        expect = int(sys.argv[sys.argv.index("--expect") + 1])
        args = [a for a in args if a != str(expect)]
    main(*args[:5], expect=expect)
