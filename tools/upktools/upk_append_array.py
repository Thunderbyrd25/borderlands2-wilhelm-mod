"""
Append elements to one object ArrayProperty inside an export (4-byte object references), re-emitting
the export at the end of the file since its size grows. The mirror of upk_truncate_array.py.

    python upk_append_array.py <in.upk> <out.upk> <export path>[|<class leaf>] <tag path> <object path>[|<class leaf>] ...

The tag path follows upk_set_tag.py (top level or nested, e.g. ClassModDefinitions,
BehaviorSequences[0].BehaviorData2 is NOT allowed here; struct arrays have no fixed element).
Written 2026-09-15 to put Projection (TPS's Holodome purple) into the base class-mod balance's
ClassModDefinitions next to the ten standard definitions. Run digijack_shadercache.py afterwards
(tables at EOF).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_set_array_elem import walk  # noqa: E402
from upk_set_tag import resolve_obj  # noqa: E402


def main(src, dst, export_path, tag_path, values):
    pkg = Pkg(src)
    cls = None
    if "|" in export_path:
        export_path, cls = export_path.split("|", 1)
    idx = pkg.find(export_path, cls)
    refs = [resolve_obj(pkg, v) for v in values]
    ecls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    hits = []
    walk(pkg, off + hdr, off + size, "", hits)
    arr = [h for h in hits if h[0] == tag_path and h[1] == "ArrayProperty"]
    if len(arr) != 1:
        raise SystemExit(f"{tag_path}: {len(arr)} object-array matches; tags: {[h[0] for h in hits][:40]}")
    _, kind, body, blen = arr[0]
    t = pkg.t
    count = struct.unpack_from("<i", t, body - 4)[0]
    if count and blen // count != 4:
        raise SystemExit(f"{tag_path}: elements are {blen // count} bytes, not object references")
    size_pos = body - 12
    psize = blen + 4
    added = b"".join(struct.pack("<i", r) for r in refs)
    blob = bytearray(t[off:off + size])
    rel_size, rel_count, rel_end = size_pos - off, body - 4 - off, body + blen - off
    struct.pack_into("<i", blob, rel_size, psize + len(added))
    struct.pack_into("<i", blob, rel_count, count + len(refs))
    blob = bytes(blob[:rel_end]) + added + bytes(blob[rel_end:])
    data = bytearray(t)
    new_off = len(data)
    data += blob
    p = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, p + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{export_path}.{tag_path}: {count} -> {count + len(refs)} elements (+{[pkg.full_path(r) for r in refs]}); "
          f"export {size} B @ {off} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    if len(sys.argv) < 6:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:])
