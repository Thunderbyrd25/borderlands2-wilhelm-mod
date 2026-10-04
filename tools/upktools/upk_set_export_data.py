"""
Replace one export's serialized data with a small tagged-property block built
from a spec, appended at the end of the file (the export entry's size/offset
are re-pointed; nothing else moves).

    python upk_set_export_data.py <in.upk> <out.upk> <export path> <Prop=Type=Value> [...]

Types: obj (value = object path), name (value = name string), float, int, bool.
For a component export the 8-byte native header is kept; plain objects keep
their 4-byte NetIndex. Use: give a retyped stub (upk_neutralize --retype) the
one property its new class needs, e.g. a FlagExpressionEvaluator its
FlagDefinition, so the engine never dereferences None.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_set_prop import resolve  # noqa: E402


def main(src, dst, export_path, specs):
    pkg = Pkg(src)
    idx = pkg.find(export_path)
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    names = {n: i for i, n in enumerate(pkg.names)}

    def fname(s):
        if s not in names:
            raise SystemExit(f"name {s!r} is not in the name table (add it with upk_add_names.py first)")
        return struct.pack("<ii", names[s], 0)

    blob = bytes(pkg.t[off:off + hdr])
    for spec in specs:
        prop, ptype, value = spec.split("=", 2)
        if ptype == "obj":
            body = struct.pack("<i", resolve(pkg, value))
            blob += fname(prop) + fname("ObjectProperty") + struct.pack("<ii", 4, 0) + body
        elif ptype == "name":
            blob += fname(prop) + fname("NameProperty") + struct.pack("<ii", 8, 0) + fname(value)
        elif ptype == "float":
            blob += fname(prop) + fname("FloatProperty") + struct.pack("<ii", 4, 0) + struct.pack("<f", float(value))
        elif ptype == "int":
            blob += fname(prop) + fname("IntProperty") + struct.pack("<ii", 4, 0) + struct.pack("<i", int(value))
        elif ptype == "bool":
            blob += fname(prop) + fname("BoolProperty") + struct.pack("<ii", 0, 0) + bytes([1 if value.lower() in ("1", "true") else 0])
        else:
            raise SystemExit(f"unknown type {ptype}")
    blob += fname("None")
    data = bytearray(pkg.t)
    new_off = len(data)
    data += blob
    # export entry: class 4, super 4, outer 4, name 8, archetype 4, flags 8 -> size @32, offset @36
    n = struct.unpack_from("<i", data, 12)[0]
    eo = struct.unpack_from("<IiiiIiIIIiiI", data, 16 + n)[4]
    p = eo
    for k in range(idx - 1):
        p += 48 + 4 * struct.unpack_from("<i", data, p + 44)[0] + 20
    struct.pack_into("<ii", data, p + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{export_path}: {size} B @ {off} -> {len(blob)} B @ {new_off} with {specs}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:])
