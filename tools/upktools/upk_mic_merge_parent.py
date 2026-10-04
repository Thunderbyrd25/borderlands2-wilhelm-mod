"""
Flatten a MaterialInstanceConstant onto its parent instance: every Texture/Scalar/Vector parameter
the parent sets and the child does not is appended to the child's arrays, so the child can be
re-parented to the master material and lose nothing.

    python upk_mic_merge_parent.py <in.upk> <out.upk> <child MIC path> <parent MIC path>

Both instances must be exports of the same package (copy the parent in with upk_copy_exports.py
first: element bytes are taken verbatim, so name and object indices have to be this package's).
The child is re-emitted at EOF with its native tail untouched; set its Parent afterwards
(upk_set_tag.py ... Parent Common_Materials.Player.Master_Player|Material) and run upk_relayout.py.
Written 2026-09-16 for Jack's B/C manufacturer skins, whose body instances are parented to the A
skin's instance in TPS (12 of 87; they rendered flat with the parent missing).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402

ARRAYS = ("TextureParameterValues", "ScalarParameterValues", "VectorParameterValues")


def tag_end(pkg, t, p):
    """End offset of the tagged property starting at p (its payload included)."""
    ptype = pkg.names[struct.unpack_from("<i", t, p + 8)[0]]
    psize = struct.unpack_from("<i", t, p + 16)[0]
    q = p + 24
    if ptype in ("StructProperty", "ByteProperty"):
        q += 8
    return q + (1 if ptype == "BoolProperty" else psize)


def top_tags(pkg, t, off, hdr, end):
    """[(name, start, end)] of the top-level tags, then the offset of the None terminator."""
    out, p = [], off + hdr
    while p < end:
        nm = pkg.names[struct.unpack_from("<i", t, p)[0]]
        if nm == "None":
            return out, p
        q = tag_end(pkg, t, p)
        out.append((nm, p, q))
        p = q
    raise SystemExit("no None terminator")


def elements(pkg, t, start, end):
    """Split an array-of-struct payload (count, then tagged elements each ending in None) into
    [(ParameterName, bytes)]."""
    ptype = pkg.names[struct.unpack_from("<i", t, start + 8)[0]]
    if ptype != "ArrayProperty":
        raise SystemExit(f"{pkg.names[struct.unpack_from('<i', t, start)[0]]} is {ptype}, not an array")
    p = start + 24
    count = struct.unpack_from("<i", t, p)[0]
    p += 4
    out = []
    for _ in range(count):
        e0, pname = p, None
        while True:
            nm = pkg.names[struct.unpack_from("<i", t, p)[0]]
            if nm == "None":
                p += 8
                break
            if nm == "ParameterName":
                pname = pkg.names[struct.unpack_from("<i", t, p + 24)[0]]
            p = tag_end(pkg, t, p)
        out.append((pname, bytes(t[e0:p])))
    if p != end:
        raise SystemExit(f"array payload ends at {p}, tag at {end}")
    return out


def main(src, dst, child_path, parent_path):
    pkg = Pkg(src)
    t = pkg.t
    ci, pi = pkg.find(child_path, "MaterialInstanceConstant"), pkg.find(parent_path, "MaterialInstanceConstant")
    (_, _, _, _, csize, coff), (_, _, _, _, psize, poff) = pkg.exports[ci - 1], pkg.exports[pi - 1]
    hdr = 8 if is_component_class(pkg.class_of(ci)) else 4
    ctags, cnone = top_tags(pkg, t, coff, hdr, coff + csize)
    ptags, _ = top_tags(pkg, t, poff, hdr, poff + psize)
    parent_arrays = {nm: elements(pkg, t, s, e) for nm, s, e in ptags if nm in ARRAYS}
    names = {n: i for i, n in enumerate(pkg.names)}
    blob = bytearray(t[coff:coff + hdr])
    added, seen = 0, set()
    for nm, s, e in ctags:
        if nm not in ARRAYS:
            blob += t[s:e]
            continue
        seen.add(nm)
        mine = elements(pkg, t, s, e)
        have = {pn for pn, _ in mine}
        extra = [(pn, b) for pn, b in parent_arrays.get(nm, []) if pn not in have]
        merged = mine + extra
        added += len(extra)
        payload = struct.pack("<i", len(merged)) + b"".join(b for _, b in merged)
        blob += t[s:s + 16] + struct.pack("<ii", len(payload), 0) + payload
    for nm in ARRAYS:                       # arrays the child has none of but the parent does
        if nm in seen or nm not in parent_arrays or not parent_arrays[nm]:
            continue
        if nm not in names:
            raise SystemExit(f"name {nm} missing from the table (upk_add_names.py)")
        src_tag = next(s for n, s, e in ptags if n == nm)
        payload = struct.pack("<i", len(parent_arrays[nm])) + b"".join(b for _, b in parent_arrays[nm])
        blob += t[src_tag:src_tag + 16] + struct.pack("<ii", len(payload), 0) + payload
        added += len(parent_arrays[nm])
    blob += t[cnone:coff + csize]           # None terminator + native tail, verbatim
    data = bytearray(t)
    new_off = len(data)
    data += blob
    pos = entry_positions(data)[ci - 1]
    struct.pack_into("<ii", data, pos + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{child_path}: {added} parameter(s) taken from {parent_path.split('.')[-1]}; export {csize} B @ {coff} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
