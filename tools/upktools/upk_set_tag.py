"""
Set one tagged property value inside an export by its nested tag path, in place.

    python upk_set_tag.py <in.upk> <out.upk> <export path>[|<class leaf>] <tag path> <value>

Tag paths follow the dump's nesting with [k] for struct-array elements and a
trailing [k] for elements of plain object arrays, e.g.
    SkillEffectDefinitions[2].AttributeToModify      (object: target path or None)
    BehaviorSequences[0].EventData2[3].UserData.EventName   (name: must be in the name table)
    FlagChain[0].FlagDefinition                       (object)
    ContextResolverChain[0]                           (object array element)
The value type follows the tag: ObjectProperty takes an object path (class
filter with |Class) or None; NameProperty / 8-byte ByteProperty a name; Float,
Int, Bool their literals. Same-size edits only.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_set_array_elem import walk  # noqa: E402


def resolve_obj(pkg, target):
    if target in ("None", "0", ""):
        return 0
    cls = None
    if "|" in target:
        target, cls = target.split("|", 1)
    for j in range(len(pkg.exports)):
        if pkg.full_path(j + 1) == target and (cls is None or pkg.class_of(j + 1).split(".")[-1] == cls):
            return j + 1
    for i in range(len(pkg.imports)):
        if pkg.full_path(-(i + 1)) == target:
            return -(i + 1)
    raise SystemExit(f"{target}: not an export or import")


def main(src, dst, export_path, tag_path, value):
    pkg = Pkg(src)
    cls = None
    if "|" in export_path:
        export_path, cls = export_path.split("|", 1)
    idx = pkg.find(export_path, cls)
    ecls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    hits = []
    walk(pkg, off + hdr, off + size, "", hits)
    match = [h for h in hits if h[0] == tag_path]
    elem = None
    match = [h for h in match if h[1] != "StructArray"]
    if not match and tag_path.endswith("]"):
        base, k = tag_path[:-1].rsplit("[", 1)
        arr = [h for h in hits if h[0] == base and h[1] == "ArrayProperty"]
        if len(arr) == 1:
            elem = int(k)
            match = arr
    if len(match) != 1:
        raise SystemExit(f"{tag_path}: {len(match)} matches; tags: {[h[0] for h in hits][:60]}")
    path, ptype, at, psize = match[0]
    data = bytearray(pkg.t)
    if elem is not None:
        if 4 * elem >= psize:
            raise SystemExit(f"{tag_path}: index out of range ({psize // 4} elements)")
        at += 4 * elem
        old = struct.unpack_from("<i", pkg.t, at)[0]
        new = resolve_obj(pkg, value)
        struct.pack_into("<i", data, at, new)
        print(f"{export_path}.{tag_path}: {pkg.obj_path(old)} -> {pkg.obj_path(new)}")
    elif ptype in ("ObjectProperty", "ComponentProperty", "InterfaceProperty"):
        old = struct.unpack_from("<i", pkg.t, at)[0]
        new = resolve_obj(pkg, value)
        struct.pack_into("<i", data, at, new)
        print(f"{export_path}.{tag_path}: {pkg.obj_path(old)} -> {pkg.obj_path(new)}")
    elif ptype == "NameProperty" or (ptype == "ByteProperty" and psize == 8):
        names = {n: i for i, n in enumerate(pkg.names)}
        if value not in names:
            raise SystemExit(f"name {value!r} is not in the name table (upk_add_names.py first)")
        old = pkg.names[struct.unpack_from("<i", pkg.t, at)[0]]
        struct.pack_into("<ii", data, at, names[value], 0)
        print(f"{export_path}.{tag_path}: '{old}' -> '{value}'")
    elif ptype == "FloatProperty":
        old = struct.unpack_from("<f", pkg.t, at)[0]
        struct.pack_into("<f", data, at, float(value))
        print(f"{export_path}.{tag_path}: {old} -> {float(value)}")
    elif ptype == "IntProperty":
        old = struct.unpack_from("<i", pkg.t, at)[0]
        struct.pack_into("<i", data, at, int(value))
        print(f"{export_path}.{tag_path}: {old} -> {int(value)}")
    elif ptype == "BoolProperty":
        old = pkg.t[at]
        data[at] = 1 if value.lower() in ("1", "true") else 0
        print(f"{export_path}.{tag_path}: {bool(old)} -> {bool(data[at])}")
    elif ptype == "ByteProperty":
        old = pkg.t[at]
        data[at] = int(value)
        print(f"{export_path}.{tag_path}: {old} -> {int(value)}")
    elif ptype in ("Struct:Rotator", "Struct:Vector") and psize == 12:
        fmt = "<iii" if ptype == "Struct:Rotator" else "<fff"
        parts = [x.strip() for x in value.strip("()").split(",")]
        vals = [int(x) for x in parts] if ptype == "Struct:Rotator" else [float(x) for x in parts]
        old = struct.unpack_from(fmt, pkg.t, at)
        struct.pack_into(fmt, data, at, *vals)
        print(f"{export_path}.{tag_path}: {old} -> {tuple(vals)}")
    else:
        raise SystemExit(f"{tag_path}: unsupported type {ptype}")
    open(dst, "wb").write(bytes(data))
    print("wrote", dst)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1], a[2], a[3], a[4])
