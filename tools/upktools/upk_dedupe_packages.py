"""
Remove package/group names that a UPK Explorer import left present BOTH as an
export (Package object) and as an import (outer of older imports).

Vanilla cooked packages never carry the same path twice: an import may be
outered to an EXPORT (192 such in GD_Tulip_Mechro_Streaming_SF), but a given
package name is either an export or an import, not both. After importing e.g.
Mat_Math_Based_Spark+Distortion, the file gained Package exports
FX_Shared_Sparks / FX_Shared_Sparks.Materials while the old import
FX_Shared_Sparks.Materials.Mati_Spark_Generic_2 still hung off import-table
copies of those two packages. BL2 then hangs forever at "Searching for
downloadable content" (2026-09-12, bisected: the file with the 5 duplicate
pairs hangs even with every imported particle system emptied).

Fix: every import outered to a duplicate package import is re-outered to the
export twin; the orphaned duplicate import entries are overwritten with a copy
of the `Core` package import (a harmless repeat of an import that always
resolves), so no table entry moves.

Usage:  python upk_dedupe_packages.py <in.upk> <out.upk>
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402


def main(src, out):
    p = Package(src)
    d = p.buf
    exp_by_path = {}
    for j, e in enumerate(p.exports):
        try:
            exp_by_path[p.obj_path(j + 1)] = j
        except Exception:
            pass
    dup = {}   # import index -> export index
    for i in range(len(p.imports)):
        path = p.obj_path(-(i + 1))
        if path in exp_by_path:
            dup[i] = exp_by_path[path]
            print(f"duplicate: {path}  import#{i} / export#{exp_by_path[i] if False else exp_by_path[path]}")
    if not dup:
        print("no duplicate package paths; nothing to do")
        return
    core = p.find_import("Core")
    assert core is not None, "no Core package import to reuse"
    import_pos = p.import_off
    reouter = 0
    for i in range(len(p.imports)):
        pos = import_pos + 28 * i
        outer = struct.unpack_from("<i", d, pos + 16)[0]
        if outer < 0 and (-outer - 1) in dup:
            new_outer = dup[-outer - 1] + 1
            struct.pack_into("<i", d, pos + 16, new_outer)
            reouter += 1
    for j, e in enumerate(p.exports):
        if e["outer"] < 0 and (-e["outer"] - 1) in dup:
            struct.pack_into("<i", d, e["entry_pos"] + 8, dup[-e["outer"] - 1] + 1)
            reouter += 1
            print(f"   export {p.obj_path(j + 1)} re-outered to the export twin")
    # any tagged-property object reference to a duplicate import?
    hits = 0
    for j, e in enumerate(p.exports):
        blob = d[e["off"]:e["off"] + e["size"]]
        for i in dup:
            needle = struct.pack("<i", -(i + 1))
            k = blob.find(needle)
            while k != -1:
                if k % 4 == 0:
                    hits += 1
                k = blob.find(needle, k + 1)
    print(f"re-outered {reouter} table entries; {hits} aligned in-data references to the duplicates (expected 0)")
    core_entry = bytes(d[import_pos + 28 * core: import_pos + 28 * core + 28])
    for i in dup:
        d[import_pos + 28 * i: import_pos + 28 * i + 28] = core_entry
    open(out, "wb").write(bytes(d))
    # verify
    q = Package(out)
    exps = set()
    for j in range(len(q.exports)):
        try:
            exps.add(q.obj_path(j + 1))
        except Exception:
            pass
    left = [q.obj_path(-(i + 1)) for i in range(len(q.imports)) if q.obj_path(-(i + 1)) in exps]
    print(f"wrote {out}; duplicate paths remaining: {len(left)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
