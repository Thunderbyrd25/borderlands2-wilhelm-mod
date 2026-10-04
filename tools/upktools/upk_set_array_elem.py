"""
Set one element of an object-reference array inside an export, addressed by
its nested tag path, in place.

    python upk_set_array_elem.py <in.upk> <out.upk> <export path> <tag path> <index> <target object path | None>

The tag path uses the dump's nesting with [k] for struct-array elements, e.g.
    Tiers[0].Skills          (a SkillTreeBranchDefinition tier's skill slot)
    BehaviorSequences[0].BehaviorData2[11].OutputLinks   (see upk_bpd_graph.py)
Used 2026-09-13 to point the imported TPS tree root's action-skill tier at
GD_Doppelganger_Skills.Action.Skill_DeathTrap.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_set_prop import resolve  # noqa: E402

ATOMIC = {"Vector", "Rotator", "Color", "LinearColor", "Vector2D", "Guid", "Quat", "Box", "Matrix", "Plane"}


def walk(pkg, p, end, prefix, hits):
    """Collect (path, type, value offset, size) for every tag in [p, end); returns the offset after None."""
    while p + 8 <= end:
        pname, q = pkg.fname(p)
        if pname == "None":
            return q
        ptype, q = pkg.fname(q)
        psize, arr = struct.unpack_from("<ii", pkg.t, q)
        q += 8
        path = f"{prefix}{pname}" + (f"#{arr}" if arr else "")      # static-array elements: Name#k
        if ptype == "StructProperty":
            sname, q = pkg.fname(q)
            if sname not in ATOMIC:
                walk(pkg, q, q + psize, path + ".", hits)
            else:
                hits.append((path, "Struct:" + sname, q, psize))      # Rotator / Vector / Color ... as one hit
            q += psize
        elif ptype == "ByteProperty":
            q += 8
            hits.append((path, ptype, q, psize))
            q += psize
        elif ptype == "BoolProperty":
            hits.append((path, ptype, q, 1))
            q += 1
        elif ptype == "ArrayProperty":
            count = struct.unpack_from("<i", pkg.t, q)[0]
            body, blen = q + 4, psize - 4
            is_struct = False
            if count and blen != 4 * count and blen != 8 * count:
                try:
                    n0, _ = pkg.fname(body)
                    t0, _ = pkg.fname(body + 8)
                    is_struct = n0 == "None" or t0.endswith("Property")
                except Exception:
                    is_struct = False
            if is_struct:
                hits.append((path, "StructArray", body, blen))           # the array itself (upk_truncate_array.py)
                r = body
                for k in range(count):
                    r = walk(pkg, r, body + blen, f"{path}[{k}].", hits)
            else:
                hits.append((path, ptype, body, blen))
            q += psize
        else:
            hits.append((path, ptype, q, psize))
            q += psize
        p = q
    return p


def main(src, dst, export_path, tag_path, index, target):
    pkg = Pkg(src)
    idx = pkg.find(export_path)
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    hits = []
    walk(pkg, off + hdr, off + size, "", hits)
    match = [h for h in hits if h[0] == tag_path and h[1] == "ArrayProperty"]
    if len(match) != 1:
        raise SystemExit(f"{tag_path}: {len(match)} matching arrays; known tags: {[h[0] for h in hits][:40]}")
    _, _, body, blen = match[0]
    if blen != 4 * (blen // 4) or index < 0 or 4 * index >= blen:
        raise SystemExit(f"{tag_path}: element {index} out of range ({blen // 4} elements)")
    at = body + 4 * index
    old = struct.unpack_from("<i", pkg.t, at)[0]
    new = resolve(pkg, target)
    data = bytearray(pkg.t)
    struct.pack_into("<i", data, at, new)
    open(dst, "wb").write(bytes(data))
    print(f"{export_path}.{tag_path}[{index}]: {pkg.obj_path(old)} -> {pkg.obj_path(new)}  (wrote {dst})")


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1], a[2], a[3], int(a[4]), a[5])
