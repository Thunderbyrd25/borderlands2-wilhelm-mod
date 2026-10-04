"""
Re-point the texture list of a MaterialInstanceConstant's native tail after upk_copy_exports.py
copied it verbatim from another package: each object index in the list (count at tail+32, refs from
+36) is resolved to a path in the SOURCE package and looked up in ours (exports first, then imports).

    python upk_remap_mic_tail.py <ours.upk> <source.upk> <out.upk> <mic path>

For a BL2-compiled instance copied between BL2 packages (Axton's Bloody Harvest pumpkin head onto
Jack, 2026-09-16) the rest of the tail (the static-permutation resource with its shader-map ids)
is already valid here. Only the texture references are file-specific. TPS instances still need
upk_graft_tail.py (their resource is TPS-compiled).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402


def index_of(p, path):
    j = p.find_export(path)
    if j is not None:
        return j + 1
    for i in range(len(p.imports)):
        if p.obj_path(-i - 1) == path:
            return -i - 1
    return None


def main(ours, source, dst, mic):
    p, s = Package(ours), Package(source)
    e, _, tail = trailer(p, mic)
    _, _, stail = trailer(s, mic)
    if len(tail) != len(stail):
        raise SystemExit(f"{mic}: tail is {len(tail)} B here, {len(stail)} B in the source; not a verbatim copy")
    count = struct.unpack_from("<i", tail, 32)[0]
    if not 0 < count < 64:
        raise SystemExit(f"{mic}: texture list count {count} at tail+32 looks wrong")
    new = bytearray(tail)
    notes = []
    for k in range(count):
        src_idx = struct.unpack_from("<i", stail, 36 + 4 * k)[0]
        if src_idx == 0:
            continue
        path = s.obj_path(src_idx)
        ours_idx = index_of(p, path)
        if ours_idx is None:
            raise SystemExit(f"{mic}: texture {path} (source index {src_idx}) is not in ours; copy it or add the import")
        struct.pack_into("<i", new, 36 + 4 * k, ours_idx)
        notes.append(f"{path.split('.')[-1]}:{src_idx}->{ours_idx}")
    tail_off = e["off"] + e["size"] - len(tail)
    data = bytearray(p.buf)
    data[tail_off:tail_off + len(tail)] = new
    open(dst, "wb").write(bytes(data))
    print(f"{mic}: {count} texture reference(s) remapped [{', '.join(notes)}]; wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
