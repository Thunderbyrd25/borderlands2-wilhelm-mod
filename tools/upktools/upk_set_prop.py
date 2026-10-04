"""
Set a top-level object-reference property of one export, by property name.

    python upk_set_prop.py <in.upk> <out.upk> <export path> <PropertyName> <target object path | None>

Unlike upk_set_objref.py (which replaces every occurrence of an old reference
value inside the export) this addresses the property by name, so it can fill a
reference that is currently None; e.g. the AIClass / BodyClass a UPK Explorer
import had to leave unresolved because the target group was imported later.
By default only top-level ObjectProperty / ComponentProperty tags are handled;
--nested finds the property anywhere inside structs / struct arrays (it must
occur exactly once). In place, same size, nothing moves.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402


def resolve(pkg, path):
    if path == "None":
        return 0
    for j in range(len(pkg.exports)):
        if pkg.obj_path(j + 1) == path:
            return j + 1
    for i in range(len(pkg.imports)):
        if pkg.obj_path(-(i + 1)).replace("(import)", "") == path:
            return -(i + 1)
    raise SystemExit(f"not found in file: {path}")


ATOMIC = {"Vector", "Rotator", "Color", "LinearColor", "Vector2D", "Guid", "Quat", "Box", "Matrix", "Plane"}


def _walk(pkg, p, end, prop, hits):
    """Collect value offsets of every object property named `prop` in [p, end), descending into structs and struct arrays."""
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
                _walk(pkg, q, q + psize, prop, hits)
            q += psize
        elif ptype == "ByteProperty":
            q += 8 + psize
        elif ptype == "BoolProperty":
            q += 1
        elif ptype == "ArrayProperty":
            count = struct.unpack_from("<i", pkg.t, q)[0]
            body, blen = q + 4, psize - 4
            if count and blen != 4 * count and blen != 8 * count:
                r = body
                for _ in range(count):              # struct elements: consecutive tagged blocks
                    try:
                        n0, _ = pkg.fname(r)
                        t0, _ = pkg.fname(r + 8)
                        if not (n0 == "None" or t0.endswith("Property")):
                            break
                    except Exception:
                        break
                    r = _walk(pkg, r, body + blen, prop, hits)
            q += psize
        else:
            if pname == prop and ptype in ("ObjectProperty", "ComponentProperty", "InterfaceProperty"):
                hits.append(q)
            q += psize
        p = q
    return p


def find_prop(pkg, idx, prop, nested=False):
    """Offset of the value of property `prop` in export idx (top level, or anywhere with nested=True), or None."""
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    hits = []
    if nested:
        _walk(pkg, off + hdr, off + size, prop, hits)
        if len(hits) > 1:
            raise SystemExit(f"{prop} occurs {len(hits)} times in {pkg.obj_path(idx)}; refusing to guess")
        return hits[0] if hits else None
    p = off + hdr
    end = off + size
    while p < end:
        pname, q = pkg.fname(p)
        if pname == "None":
            return None
        ptype, q = pkg.fname(q)
        psize, arr = struct.unpack_from("<ii", pkg.t, q)
        q += 8
        if ptype == "StructProperty":
            q += 8                               # struct name
        elif ptype == "ByteProperty":
            q += 8                               # enum name
        if pname == prop and ptype in ("ObjectProperty", "ComponentProperty", "InterfaceProperty"):
            return q
        if ptype == "BoolProperty":
            q += 1
        else:
            q += psize
        p = q
    return None


def main(src, dst, export_path, prop, target, nested=False):
    pkg = Pkg(src)
    idx = pkg.find(export_path)
    at = find_prop(pkg, idx, prop, nested)
    if at is None:
        raise SystemExit(f"{export_path} has no {'' if nested else 'top-level '}object property {prop}")
    old = struct.unpack_from("<i", pkg.t, at)[0]
    new = resolve(pkg, target)
    data = bytearray(pkg.t)
    struct.pack_into("<i", data, at, new)
    open(dst, "wb").write(bytes(data))
    print(f"{export_path}.{prop}: {pkg.obj_path(old)} -> {pkg.obj_path(new)}  (wrote {dst})")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(*args[:5], nested="--nested" in sys.argv)
