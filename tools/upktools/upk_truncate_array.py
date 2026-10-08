"""
Drop the trailing elements of one ArrayProperty inside an export (object arrays and struct arrays),
re-emitting the export at the end of the file since its size shrinks.

    python upk_truncate_array.py <in.upk> <out.upk> <export path>[|<class leaf>] <tag path> <new count>

The tag path follows upk_set_tag.py (top level or nested, e.g. CustomPresentations, UIStatList,
BehaviorSequences[0].BehaviorData2). Struct-array elements are found by walking their tagged blocks.
Written 2026-09-15 for the class mods built from BL2 templates: a UIStatList line for a stat the new
item no longer has, a custom presentation ("Increases Action Skill Cooldown Rate") the card should
not repeat. Run digijack_shadercache.py afterwards (tables at EOF).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_set_array_elem import walk  # noqa: E402


def main(src, dst, export_path, tag_path, new_count):
    pkg = Pkg(src)
    cls = None
    if "|" in export_path:
        export_path, cls = export_path.split("|", 1)
    idx = pkg.find(export_path, cls)
    ecls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    hits = []
    walk(pkg, off + hdr, off + size, "", hits)
    # a struct array shows up as its elements' tags (path[k].field); an object array as one ArrayProperty hit
    arr = [h for h in hits if h[0] == tag_path and h[1] in ("ArrayProperty", "StructArray")]
    if len(arr) != 1:
        raise SystemExit(f"{tag_path}: {len(arr)} array matches; tags: {[h[0] for h in hits][:40]}")
    _, kind, body, blen = arr[0]
    t = pkg.t
    count = struct.unpack_from("<i", t, body - 4)[0]
    if new_count >= count:
        raise SystemExit(f"{tag_path}: has {count} elements, nothing to drop")
    if kind == "ArrayProperty":
        esize = blen // count
        cut_from = body + esize * new_count
    else:
        r = body
        starts = []
        for k in range(count):
            starts.append(r)
            r = walk(pkg, r, body + blen, f"{tag_path}[{k}].", [])
        assert r == body + blen, "struct array does not end where its size says"
        cut_from = starts[new_count]
    cut_to = body + blen
    size_pos = body - 12
    psize = blen + 4
    removed = cut_to - cut_from
    blob = bytearray(t[off:off + size])
    rel_size, rel_from, rel_to, rel_count = size_pos - off, cut_from - off, cut_to - off, body - 4 - off
    struct.pack_into("<i", blob, rel_size, psize - removed)
    struct.pack_into("<i", blob, rel_count, new_count)
    # a nested array: every array it sits in shrinks by as much (their size fields, 12 bytes before their bodies);
    # left alone, WeaponActions / Actions of a weapon hold kept their old sizes and the export stopped parsing
    # (Wilhelm's 1st-person melee, 2026-10-07)
    for h_path, h_kind, h_body, h_len in hits:
        if h_path != tag_path and h_kind in ("ArrayProperty", "StructArray") and h_body <= cut_from and cut_to <= h_body + h_len:
            rel = h_body - 12 - off
            struct.pack_into("<i", blob, rel, struct.unpack_from("<i", blob, rel)[0] - removed)
    blob = bytes(blob[:rel_from]) + bytes(blob[rel_to:])
    data = bytearray(t)
    new_off = len(data)
    data += blob
    p = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, p + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{export_path}.{tag_path}: {count} -> {new_count} elements ({removed} B dropped); export {size} B @ {off} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]))
