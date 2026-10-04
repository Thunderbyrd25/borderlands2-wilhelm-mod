"""
Turn literal 'Foo_3' export names into FName('Foo', 4), the way the engine spells them.
    python upk_fix_name_numbers.py <in.upk> <out.upk> [--dry]

UE3 builds every FName from a string by splitting a trailing _<digits> (no leading zero) into the
name NUMBER: the export 'ParticleModuleSpawn_14' is stored as ('ParticleModuleSpawn', 15). Our copy /
clone / rename tools wrote the whole string as the name until 2026-09-15, so 493 objects copied from
TPS (particle modules, emitters, LOD levels, behavior providers) displayed correctly but could never
be found by path from the SDK; FName('...Spawn_14') from a path never equals the literal pair;
which is also why rooting.py reported them "not resident". References are by index, so nothing else
changes; the literal strings stay in the name table unused. Requires the tables-at-EOF layout
(digijack_shadercache.py): base names missing from the table are appended.
"""

import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_fix_archetypes import Table, split_fname  # noqa: E402


def main(src: str, dst: str, dry: bool) -> None:
    tb = Table(open(src, "rb").read())
    entries = []
    p = tb.eo
    for _ in range(tb.ec):
        entries.append(p)
        p += 48 + 4 * struct.unpack_from("<i", tb.t, p + 44)[0] + 20
    todo = []
    for pos in entries:
        nm, ni = struct.unpack_from("<ii", tb.t, pos + 12)
        if ni:
            continue
        base, number = split_fname(tb.names[nm])
        if number:
            todo.append((pos, base, number, tb.names[nm]))
    print(f"{len(todo)} export names to split")
    if dry or not todo:
        return
    for base in sorted({b for _, b, _, _ in todo}):
        tb.ensure_name(base)                  # may shift the import/export tables: entry offsets are re-read below
    entries = []
    p = tb.eo
    for _ in range(tb.ec):
        entries.append(p)
        p += 48 + 4 * struct.unpack_from("<i", tb.t, p + 44)[0] + 20
    fixed = 0
    for pos in entries:
        nm, ni = struct.unpack_from("<ii", tb.t, pos + 12)
        if ni:
            continue
        base, number = split_fname(tb.names[nm])
        if number:
            struct.pack_into("<ii", tb.t, pos + 12, tb.name_index[base], number)
            fixed += 1
    tb.write_header()
    open(dst, "wb").write(bytes(tb.t))
    print(f"fixed {fixed} names; wrote {dst}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0], args[1], "--dry" in sys.argv)
