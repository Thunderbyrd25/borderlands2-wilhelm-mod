"""
Insert one top-level tagged property (Int / Float / Bool / Object) into an export that lacks it, before
its None terminator; the export is re-emitted at EOF and the entry re-pointed.

    python upk_add_tag.py <in.upk> <out.upk> <export path>[|<class leaf>] <PropertyName> <Int|Float|Bool|Object> <value>

The property name and the type name must be in the name table (upk_add_names.py). Written
2026-09-16 for the CustomizationDefinition copies whose Gaige template sat at ProfileEntryIndex 0
(tag omitted) while ours needs 900+. Run upk_relayout.py afterwards.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_set_tag import resolve_obj  # noqa: E402


def main(src, dst, export_path, prop, kind, value):
    pkg = Pkg(src)
    cls = None
    if "|" in export_path:
        export_path, cls = export_path.split("|", 1)
    idx = pkg.find(export_path, cls)
    ecls, sup, outer, name, size, off = pkg.exports[idx - 1]
    t = pkg.t
    names = {n: i for i, n in enumerate(pkg.names)}
    typ = {"Int": "IntProperty", "Float": "FloatProperty", "Bool": "BoolProperty", "Object": "ObjectProperty"}[kind]
    for n in (prop, typ, "None"):
        if n not in names:
            raise SystemExit(f"name {n!r} not in the name table (upk_add_names.py first)")
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    # walk the top-level tags to the None terminator
    p = off + hdr
    end = off + size
    while True:
        nm = pkg.names[struct.unpack_from("<i", t, p)[0]]
        if nm == "None":
            break
        ptype = pkg.names[struct.unpack_from("<i", t, p + 8)[0]]
        psize = struct.unpack_from("<i", t, p + 16)[0]
        p += 24
        if ptype in ("StructProperty", "ByteProperty"):
            p += 8
        p += 1 if ptype == "BoolProperty" else psize
    none_at = p
    if kind == "Int":
        payload = struct.pack("<i", int(value)); psize = 4
    elif kind == "Float":
        payload = struct.pack("<f", float(value)); psize = 4
    elif kind == "Bool":
        payload = bytes([1 if value.lower() in ("1", "true") else 0]); psize = 0
    else:
        payload = struct.pack("<i", resolve_obj(pkg, value)); psize = 4
    tag = struct.pack("<iiiiii", names[prop], 0, names[typ], 0, psize, 0) + payload
    blob = bytes(t[off:none_at]) + tag + bytes(t[none_at:end])
    data = bytearray(t)
    new_off = len(data)
    data += blob
    pos = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, pos + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{export_path}: {prop} ({typ}) = {value} inserted; export {size} B @ {off} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:7])
