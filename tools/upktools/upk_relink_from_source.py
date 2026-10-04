"""
Restore object references a UPK Explorer import left at None, from the source
package, wherever the source's target now exists in our file.

    python upk_relink_from_source.py <ours.upk> <source.upk> <out.upk> [--dry] [--roots=A,B] [--replace]

For every export whose path exists in the source with the same serialized
size, the tagged properties are walked in lockstep (the import copies the
block verbatim apart from remapped indices): every ObjectProperty value;
top level, inside structs, struct arrays and plain object arrays; is
compared. Where ours is None and the source's target maps to an object in our
file (same path, else unique leaf match with group disambiguation), the
reference is written. --replace also rewrites references that differ from the
mapped source target (stand-ins); without it those are only reported. Same
length edits, nothing moves.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_copy_exports import ARRAY_KINDS  # noqa: E402 ; the script-package catalogue of object arrays (object_arrays.json)

ATOMIC = {"Vector", "Rotator", "Color", "LinearColor", "Vector2D", "Guid", "Quat", "Box", "Matrix", "Plane"}
# plain 4-byte arrays that hold object references (everything else; animation keys, node children indices; is ints)
OBJECT_ARRAYS = {"Skills", "Knowledge", "Prioritization", "ValueResolverChain", "ContextResolverChain", "Limits", "Materials",
                 "AnimSets", "DialogGroups", "ResourcePools", "Sockets", "Attachments", "SkillEffects", "ParticleEffects"}


def object_slots(pkg, p, end, out):
    """Offsets of every object-reference value in the tagged block [p, end); returns the offset after None."""
    while p + 8 <= end:
        pname, q = pkg.fname(p)
        if pname == "None":
            return q
        ptype, q = pkg.fname(q)
        psize, arr = struct.unpack_from("<ii", pkg.t, q)
        q += 8
        if ptype == "StructProperty":
            sname, q = pkg.fname(q)
            if sname not in ATOMIC:
                object_slots(pkg, q, q + psize, out)
            q += psize
        elif ptype == "ByteProperty":
            q += 8 + psize
        elif ptype == "BoolProperty":
            q += 1
        elif ptype == "ArrayProperty":
            count = struct.unpack_from("<i", pkg.t, q)[0]
            body, blen = q + 4, psize - 4
            handled = False
            if count and blen != 4 * count and blen != 8 * count:
                try:
                    n0, _ = pkg.fname(body)
                    t0, _ = pkg.fname(body + 8)
                    if n0 == "None" or t0.endswith("Property"):
                        r = body
                        for _ in range(count):
                            r = object_slots(pkg, r, body + blen, out)
                        handled = True
                except Exception:
                    handled = False
            if not handled and count and blen == 4 * count and (pname in OBJECT_ARRAYS or ARRAY_KINDS.get(pname) == "object"):
                for k in range(count):
                    out.append((f"{pname}[{k}]", body + 4 * k))
            q += psize
        else:
            if ptype in ("ObjectProperty", "ComponentProperty", "InterfaceProperty"):
                out.append((pname, q))
            q += psize
        p = q
    return p


def main(src, source_path, out, dry=False, roots=None, replace=False):
    ours, tps = Pkg(src), Pkg(source_path)
    data = bytearray(ours.t)
    our_paths = {ours.obj_path(j + 1): j + 1 for j in range(len(ours.exports))}
    our_imports = {ours.obj_path(-(i + 1)).replace("(import)", ""): -(i + 1) for i in range(len(ours.imports))}
    our_leaf = {}
    for path, idx in list(our_paths.items()) + list(our_imports.items()):
        our_leaf.setdefault(path.split(".")[-1], []).append(idx)
    tps_paths = {tps.obj_path(j + 1): j + 1 for j in range(len(tps.exports))}

    def map_obj(v):
        if v == 0:
            return 0, "none"
        path = tps.obj_path(v).replace("(import)", "")
        if path in our_paths:
            return our_paths[path], "path"
        if path in our_imports:
            return our_imports[path], "path"
        cands = our_leaf.get(path.split(".")[-1], [])
        if len(cands) > 1:
            group = path.split(".")[-2] if "." in path else ""
            narrowed = [c for c in cands if (ours.obj_path(c).replace("(import)", "").split(".")[-2:-1] or [""])[0] == group]
            if len(narrowed) == 1:
                cands = narrowed
        if len(cands) == 1:
            return cands[0], "leaf"
        return None, f"unmapped ({len(cands)} candidates)" if cands else "unmapped"

    filled = replaced = differing = 0
    for j in range(len(ours.exports)):
        path = ours.obj_path(j + 1)
        if roots and not any(path == r or path.startswith(r + ".") for r in roots):
            continue
        if path not in tps_paths:
            continue
        oi, ti = j + 1, tps_paths[path]
        oe, te = ours.exports[oi - 1], tps.exports[ti - 1]
        if oe[4] != te[4]:
            continue
        hdr = 8 if is_component_class(ours.class_of(oi)) else 4
        t_slots, o_slots = [], []
        try:
            object_slots(tps, te[5] + hdr, te[5] + te[4], t_slots)
            object_slots(ours, oe[5] + hdr, oe[5] + oe[4], o_slots)
        except Exception:
            continue
        if len(t_slots) != len(o_slots):
            continue
        for (tname, toff), (oname, ooff) in zip(t_slots, o_slots):
            tv = struct.unpack_from("<i", tps.t, toff)[0]
            ov = struct.unpack_from("<i", ours.t, ooff)[0]
            if tv == 0:
                continue
            mapped, how = map_obj(tv)
            if mapped is None:
                continue
            if ov == 0:
                struct.pack_into("<i", data, ooff, mapped)
                filled += 1
                print(f"  fill    {path.split('.')[-1]}.{tname}: None -> {ours.obj_path(mapped)} [{how}]")
            elif ov != mapped:
                cur = ours.obj_path(ov)
                if replace:
                    struct.pack_into("<i", data, ooff, mapped)
                    replaced += 1
                    print(f"  replace {path.split('.')[-1]}.{tname}: {cur} -> {ours.obj_path(mapped)} [{how}]")
                else:
                    differing += 1
                    print(f"  differs {path.split('.')[-1]}.{tname}: ours {cur} vs source {tps.obj_path(tv)} -> would map to {ours.obj_path(mapped)}")
    print(f"{filled} filled, {replaced} replaced, {differing} left differing")
    if not dry:
        open(out, "wb").write(bytes(data))
        print("wrote", out)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    roots = None
    for a in sys.argv:
        if a.startswith("--roots="):
            roots = [r for r in a[len("--roots="):].split(",") if r]
    main(args[0], args[1], args[2] if len(args) > 2 else None, "--dry" in sys.argv, roots, "--replace" in sys.argv)
