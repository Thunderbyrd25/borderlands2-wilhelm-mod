"""
Replace every tagged-property reference to one object with another, across
the whole package (native tails excluded; use upk_bpd_tail_set.py).

    python upk_replace_ref.py <in.upk> <out.upk> <old path>[|<class leaf>] <new path>[|<class leaf>]

Used 2026-09-13 to swap Company Man's gear-count attribute for a designer
attribute driven from Python. Same-size edits only.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_relink_from_source import object_slots  # noqa: E402
from upk_set_tag import resolve_obj  # noqa: E402


def main(src, dst, old, new):
    pkg = Pkg(src)
    old_idx, new_idx = resolve_obj(pkg, old), resolve_obj(pkg, new)
    data = bytearray(pkg.t)
    n = 0
    for j in range(len(pkg.exports)):
        e = pkg.exports[j]
        cls = pkg.class_of(j + 1).split(".")[-1]
        hdr = 8 if is_component_class(cls) else 4
        slots = []
        try:
            object_slots(pkg, e[5] + hdr, e[5] + e[4], slots)
        except Exception:
            continue
        for name, off in slots:
            if struct.unpack_from("<i", pkg.t, off)[0] == old_idx:
                struct.pack_into("<i", data, off, new_idx)
                n += 1
                print(f"  {pkg.obj_path(j + 1)}.{name}")
    open(dst, "wb").write(bytes(data))
    print(f"{n} reference(s) {pkg.obj_path(old_idx)} -> {pkg.obj_path(new_idx)}; wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
