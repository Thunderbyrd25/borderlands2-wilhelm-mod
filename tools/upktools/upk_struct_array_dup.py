"""
Grow a struct-array property to N elements by duplicating its first element (byte-exact: same
package, so names and references stay valid); set the copies' fields afterwards with
upk_set_tag.py (e.g. BalancedItems[2].InvBalanceDefinition). The export is re-emitted at EOF.

    python upk_struct_array_dup.py <in.upk> <out.upk> <export path>[|<class leaf>] <ArrayName> <N>

Written 2026-09-16 for the customization reward pools that hold several of Jack's skins (a
farmable boss key such as AlliumXmasSkins rolls one of three). Run upk_relayout.py afterwards.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_mic_merge_parent import elements, top_tags  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402


def main(src, dst, export_path, array, n):
    n = int(n)
    pkg = Pkg(src)
    t = pkg.t
    cls = None
    if "|" in export_path:
        export_path, cls = export_path.split("|", 1)
    idx = pkg.find(export_path, cls)
    _, _, _, _, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    tags, none_at = top_tags(pkg, t, off, hdr, off + size)
    blob = bytearray(t[off:off + hdr])
    done = False
    for nm, s, e in tags:
        if nm != array:
            blob += t[s:e]
            continue
        elems = elements(pkg, t, s, e)
        if not elems:
            raise SystemExit(f"{array} is empty; nothing to duplicate")
        merged = elems + [elems[0]] * (n - len(elems)) if n > len(elems) else elems[:n]
        payload = struct.pack("<i", len(merged)) + b"".join(b for _, b in merged)
        blob += t[s:s + 16] + struct.pack("<ii", len(payload), 0) + payload
        done = True
    if not done:
        raise SystemExit(f"{export_path} has no {array} tag")
    blob += t[none_at:off + size]
    data = bytearray(t)
    new_off = len(data)
    data += blob
    pos = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, pos + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{export_path}: {array} -> {n} element(s); export {size} B @ {off} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:6])
