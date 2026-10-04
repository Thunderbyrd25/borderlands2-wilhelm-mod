"""
Rename and/or re-parent exports in place (export-table entry edit only).

    python upk_rename_export.py <in.upk> <out.upk> '<export path>|<class leaf or ->|<new outer path or ->|<new leaf or ->' [...]

The new leaf must already be in the name table (upk_add_names.py). Object
references are by index, so nothing else changes. Used 2026-09-13 to move the
two cloned skill-icon textures under UI_Doppelganger_SkillIcons with the names
their movies' SWFs ask for.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg
from upk_fix_archetypes import split_fname  # noqa: E402


def entry_positions(t):
    n = struct.unpack_from("<i", t, 12)[0]
    ec, eo = struct.unpack_from("<IiiiIiIIIiiI", t, 16 + n)[3:5]
    pos, p = [], eo
    for _ in range(ec):
        pos.append(p)
        p += 48 + 4 * struct.unpack_from("<i", t, p + 44)[0] + 20
    return pos


def main(src, dst, specs):
    pkg = Pkg(src)
    data = bytearray(pkg.t)
    pos = entry_positions(data)
    names = {n: i for i, n in enumerate(pkg.names)}
    for spec in specs:
        path, cls, outer_path, leaf = spec.split("|")
        idx = next((j + 1 for j in range(len(pkg.exports)) if pkg.full_path(j + 1) == path
                    and (cls in ("", "-") or pkg.class_of(j + 1).split(".")[-1] == cls)), None)
        if idx is None:
            raise SystemExit(f"not found: {path}" + (f" [{cls}]" if cls not in ("", "-") else ""))
        p = pos[idx - 1]
        if outer_path not in ("", "-"):
            struct.pack_into("<i", data, p + 8, pkg.find(outer_path))
        if leaf not in ("", "-"):
            base, number = split_fname(leaf)          # 'Foo_3' is FName('Foo', 4)
            if base not in names:
                raise SystemExit(f"name {base!r} is not in the name table (upk_add_names.py first)")
            struct.pack_into("<ii", data, p + 12, names[base], number)
        print(f"  {path} [{pkg.class_of(idx).split('.')[-1]}] -> outer {outer_path}, name {leaf}")
    open(dst, "wb").write(bytes(data))
    print("wrote", dst)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
