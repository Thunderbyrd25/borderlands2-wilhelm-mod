"""
Append clones of one export (same class, outer, flags and serialized data)
under new names, to a package whose name/import/export tables sit at the end
of the file (run digijack_shadercache.py first if they do not).

    python upk_clone_exports.py <in.upk> <out.upk> '<template path>|<class leaf>|<outer path or ->|<new leaf>' [...]

The new export entries are appended to the export table, their data after it,
names are added when missing, and ExportCount / the generation's export count
are updated. BL2 ignores the cooked package's depends map (measured: a file
whose map no longer spans every export loads fine), so it is left alone.
Used 2026-09-13 to mint two extra single-image skill-icon movies from
Gaige's SkillIcon-Mechro02 when Jack's 38 icons outnumbered the 36 spares.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_fix_archetypes import Table, split_fname  # noqa: E402


def entry_span(t, p):
    return 48 + 4 * struct.unpack_from("<i", t, p + 44)[0] + 20


def main(src, dst, specs):
    """specs: 'template path|class leaf|outer path or -|new leaf name'; all clones appended in one pass."""
    pkg = Pkg(src)
    tb = Table(pkg.t)
    parsed = [spec.split("|") for spec in specs]
    for _, _, _, leaf in parsed:
        tb.ensure_name(split_fname(leaf)[0])   # inserts into the name table, shifting the tables after it: do this before locating entries
    p = tb.eo
    entries = []
    for k in range(tb.ec):
        span = entry_span(tb.t, p)
        entries.append((p, span))
        p += span
    assert p == len(tb.t), f"export table must end the file (ends {p}, file {len(tb.t)})"
    jobs = []
    for template_path, cls, outer_path, leaf in parsed:
        tidx = pkg.find(template_path, cls or None)
        tpos, tspan = entries[tidx - 1]
        outer_idx = pkg.exports[tidx - 1][2] if outer_path in ("", "-") else pkg.find(outer_path)
        jobs.append((template_path, tidx, bytes(tb.t[tpos:tpos + tspan]), outer_idx, leaf))
    out = tb.t
    new_entries = b""
    data_blobs = b""
    base = len(out) + sum(len(e) for _, _, e, _, _ in jobs)
    for template_path, tidx, entry, outer_idx, leaf in jobs:
        cls, sup, outer, name, size, off = pkg.exports[tidx - 1]
        e = bytearray(entry)
        struct.pack_into("<i", e, 8, outer_idx)                      # OuterIndex
        base_name, number = split_fname(leaf)
        struct.pack_into("<ii", e, 12, tb.name_index[base_name], number)   # ObjectName (index, number): 'Foo_3' is ('Foo', 4)
        struct.pack_into("<ii", e, 32, size, base + len(data_blobs))  # SerialSize, SerialOffset
        new_entries += bytes(e)
        blob = bytearray(pkg.t[off:off + size])
        # NetIndex -1: not network-indexed, so the clone cannot collide with the template. Components
        # carry TemplateOwnerClass (must stay None) before NetIndex.
        struct.pack_into("<i", blob, 4 if is_component_class(pkg.class_of(tidx)) else 0, -1)
        data_blobs += bytes(blob)
        print(f"  clone {leaf} (outer {pkg.obj_path(outer_idx) if outer_idx else 'package root'}) <- {template_path.split('.')[-1]} [{pkg.class_of(tidx).split('.')[-1]}] ({size} B)")
    out += new_entries
    out += data_blobs
    tb.ec += len(jobs)
    tb.write_header()
    n = struct.unpack_from("<i", out, 12)[0]
    gpos = 16 + n + 48 + 16
    gen_count = struct.unpack_from("<i", out, gpos)[0]
    last = gpos + 4 + 12 * (gen_count - 1)
    ge, gn, gnet = struct.unpack_from("<iii", out, last)
    struct.pack_into("<iii", out, last, tb.ec, gn, gnet)
    open(dst, "wb").write(bytes(out))
    print(f"exports now {tb.ec}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
