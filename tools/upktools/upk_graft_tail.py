"""
Replace the native tail (everything after the tagged-property block) of one export with another
export's tail from the same file; the rewritten data is appended at EOF and the entry re-pointed.

    python upk_graft_tail.py <in.upk> <out.upk> <export path> <donor export path> [--map=<donor obj path>=<our obj path>,...]

--map substitutes object references in the grafted tail's texture list only (count at +32, refs
from +36): a material resource lists the textures its expressions use, and the head/skin slots
must name Jack's textures, not the donor's. Nothing else in the tail is touched (FName indices
in the static-parameter set collided with low export numbers when everything was scanned).

Written 2026-09-16 for Jack's head/skin MaterialInstanceConstants: a TPS-cooked MIC's tail is its
static-permutation resource (TPS shader-map ids, TPS object indices for the referenced textures);
the same-role Gaige MIC in the BL2 template package has a BL2-compiled one for the same parent
(Master_Player), and the parameter values the renderer binds are the tagged ones, which stay Jack's.
Run upk_relayout.py afterwards (tables at EOF).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402


def _index(p, path):
    j = p.find_export(path)
    if j is not None:
        return j + 1
    k = p.find_import(path)
    if k is not None:
        return -(k + 1)
    raise SystemExit(f"{path}: not an export or import")


def main(src, dst, path, donor, mapping=None):
    p = Package(src)
    e, props_end, tail = trailer(p, path)
    d, dprops_end, dtail = trailer(p, donor)
    if mapping:
        # the material resource's texture list: count at +32, N object indices from +36; ONLY there
        # (a blanket substitution also hit FName indices in the static-parameter set further down:
        # "Bad name index -82/485" on the first skin, 2026-09-16)
        dtail = bytearray(dtail)
        count = struct.unpack_from("<i", dtail, 32)[0]
        refs = [struct.unpack_from("<i", dtail, 36 + 4 * k)[0] for k in range(count)]
        if not 0 < count < 64 or any(v == 0 or v > len(p.exports) or -v > len(p.imports) for v in refs):
            raise SystemExit(f"{donor}: tail texture list not where expected (count {count}, refs {refs[:8]})")
        subs = {_index(p, a): _index(p, b) for a, b in mapping.items()}
        n = 0
        for k, v in enumerate(refs):
            if v in subs:
                struct.pack_into("<i", dtail, 36 + 4 * k, subs[v])
                n += 1
        print(f"  {n} of {count} texture reference(s) substituted in the donor tail: { {a.split('.')[-1]: b.split('.')[-1] for a, b in mapping.items()} }")
        dtail = bytes(dtail)
    props = bytes(p.buf[e["off"]:props_end])
    data = bytearray(p.buf)
    new_off = len(data)
    blob = props + dtail
    data += blob
    j = p.find_export(path)
    pos = entry_positions(data)[j]
    struct.pack_into("<ii", data, pos + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{path}: tail {len(tail)} B -> {len(dtail)} B from {donor}; export {e['size']} B @ {e['off']} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    mapping = {}
    for a in sys.argv[1:]:
        if a.startswith("--map="):
            for pair in a[len("--map="):].split(","):
                x, y = pair.split("=")
                mapping[x] = y
    main(args[0], args[1], args[2], args[3], mapping)
