"""
Find copied exports whose NATIVE block is still the source package's bytes.

    python upk_check_tails.py <ours.upk> <source.upk> [<stock.upk>]

upk_copy_exports.py remaps the tagged property block. Everything a class serializes itself after
that - a SkeletalMesh's bone FNames and bulk offsets, a Texture2D's mip table, a BehaviorProvider-
Definition's per-variable records, a MaterialInstanceConstant's texture list - it copies verbatim,
and those carry indices and absolute file offsets that mean something else in our file. An
unremapped tail does not fail any of the other checks: the package looks clean right up to the
point the engine desynchronises on it and dies on whatever it reads next.

Give it <stock.upk> (the unmodified version of ours) and only the copied exports are considered,
which is usually what you want.

The tail is reported when it is the same length AND byte for byte identical to the source's, so a
partly remapped tail is counted as done. Fixers, by class: upk_fix_skelmesh_copy.py,
upk_fix_texture_copy.py, upk_fix_tps_mesh_copy.py, upk_fix_bpd_tails.py, upk_remap_mic_tail.py,
upk_graft_tail.py.
"""
import collections
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402


def body_start(p, idx):
    cls = p.class_of(idx)
    off = p.exports[idx - 1][5]
    return off if cls == "Class" else off + 4 + (4 if is_component_class(cls) else 0)


def tagged_end(p, start, end):
    """Offset just past the tagged property block, or None if it does not parse as one."""
    n = len(p.names)
    q = start
    while q < end:
        i = struct.unpack_from("<i", p.t, q)[0]
        if not 0 <= i < n:
            return None
        if p.names[i] == "None":
            return q + 8
        q += 8
        i = struct.unpack_from("<i", p.t, q)[0]
        if not 0 <= i < n:
            return None
        ptype = p.names[i]
        q += 8
        size = struct.unpack_from("<i", p.t, q)[0]
        q += 8
        if size < 0 or q + size > end:
            return None
        if ptype in ("StructProperty", "ByteProperty"):
            q += 8 + size
        elif ptype == "BoolProperty":
            q += 1
        else:
            q += size
    return None


def main(ours_path, src_path, stock_path=None):
    ours, src = Pkg(ours_path), Pkg(src_path)
    stock = set()
    if stock_path:
        sp = Pkg(stock_path)
        stock = {sp.obj_path(j + 1) for j in range(len(sp.exports))}
    srci = {}
    for j in range(len(src.exports)):
        srci.setdefault(src.obj_path(j + 1), j + 1)

    counts = collections.Counter()
    rows = []
    for j in range(len(ours.exports)):
        path = ours.obj_path(j + 1)
        if path in stock:
            continue
        size, off = ours.exports[j][4], ours.exports[j][5]
        if size == 0:
            continue
        end = tagged_end(ours, body_start(ours, j + 1), off + size)
        if end is None or off + size - end <= 0:
            continue
        si = srci.get(path)
        if si is None:
            continue
        ssize, soff = src.exports[si - 1][4], src.exports[si - 1][5]
        send = tagged_end(src, body_start(src, si), soff + ssize)
        if send is None:
            continue
        if soff + ssize - send == off + size - end and ours.t[end:off + size] == src.t[send:soff + ssize]:
            cls = ours.class_of(j + 1).split(".")[-1]
            counts[cls] += 1
            rows.append((off + size - end, cls, path))

    print(f"{sum(counts.values())} export(s) whose native tail is still {os.path.basename(src_path)}'s bytes")
    for cls, n in counts.most_common():
        print(f"   {n:5d}  {cls}")
    rows.sort(reverse=True)
    if rows:
        print("\nlargest:")
        for tail, cls, path in rows[:12]:
            print(f"   {tail:9d} B  [{cls}] {path}")
    return 1 if rows else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    sys.exit(main(*sys.argv[1:4]))
