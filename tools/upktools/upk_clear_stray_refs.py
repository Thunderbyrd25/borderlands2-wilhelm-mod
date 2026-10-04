"""
Clear a stray object reference inside one export's property data, by byte offset.

    python upk_clear_stray_refs.py <in.upk> <out.upk> <export path> <offset> [<offset> ...]

The offsets are relative to the export's serialised data, as upk_dump_props reports the object and
a diff against a reference copy locates them; each named position is written as 0 (None). Nothing
moves, so no relayout is needed.

Written 2026-09-22 for GD_PlayerShared.WeaponHolds1st.WeaponHold_Player_Default in the streaming
file: the seek-free copy of that shared first-person weapon hold came out of the build with the
BWA_FireRecoil action pointing at a flag evaluator from the DeathTrap AI where the real one has
none, and an Action whose Expression does not pass is skipped, so no gun played its recoil
animation for any character once the mod was installed.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402


def main(src, dst, path, offsets):
    k = Pkg(src)
    i = k.find(path)
    if i is None:
        raise SystemExit(f"{path}: not an export of {src}")
    cls, sup, outer, name, size, off = k.exports[i - 1]
    data = bytearray(k.t)
    for rel in offsets:
        rel = int(rel)
        if not 0 <= rel <= size - 4:
            raise SystemExit(f"offset {rel} is outside the {size} byte export")
        was = struct.unpack_from("<i", data, off + rel)[0]
        if was == 0:
            print(f"   +{rel}: already None")
            continue
        struct.pack_into("<i", data, off + rel, 0)
        print(f"   +{rel}: {k.obj_path(was) if was else None} -> None")
    open(dst, "wb").write(bytes(data))
    print(f"{path}: wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
