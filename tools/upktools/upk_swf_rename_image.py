"""
Rename the image a single-icon SwfMovie asks for, inside its (zlib-compressed
CFX/CWS) RawData, and re-emit the export's data at the end of the file.

    python upk_swf_rename_image.py <in.upk> <out.upk> <movie path> <old name> <new name>

Same-length names only (the SWF tag headers are not re-sized). A cloned BL2
icon movie still names the template's image (ExportAssets + the external
image's export name and .tga file name), and UE3's GFx loader binds that
name, so two clones sharing "SkillIcon-Mechro02" both drew Company Man
(2026-09-13, v34). The movie's References[0] must be the texture carrying the
new name under the movie's outer.
"""
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_set_array_elem import walk  # noqa: E402


def main(src, dst, movie_path, old, new):
    if len(old) != len(new):
        raise SystemExit("old and new names must have the same length")
    pkg = Pkg(src)
    idx = pkg.find(movie_path, "SwfMovie")
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hits = []
    walk(pkg, off + 4, off + size, "", hits)
    raw = [h for h in hits if h[0] == "RawData" and h[1] == "ArrayProperty"]
    if len(raw) != 1:
        raise SystemExit(f"{movie_path}: RawData not found")
    _, _, body, blen = raw[0]
    swf = bytes(pkg.t[body:body + blen])
    sig = swf[:3]
    compressed = sig in (b"CFX", b"CWS")
    payload = zlib.decompress(swf[8:]) if compressed else swf[8:]
    n = payload.count(old.encode("latin1"))
    if n == 0:
        raise SystemExit(f"{old!r} not found in the SWF")
    payload = payload.replace(old.encode("latin1"), new.encode("latin1"))
    new_swf = swf[:8] + (zlib.compress(payload, 9) if compressed else payload)
    arr = struct.unpack_from("<i", pkg.t, body - 8)[0]
    blob = (bytes(pkg.t[off:body - 12]) + struct.pack("<ii", 4 + len(new_swf), arr) + struct.pack("<i", len(new_swf))
            + new_swf + bytes(pkg.t[body + blen:off + size]))
    data = bytearray(pkg.t)
    new_off = len(data)
    data += blob
    p = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, p + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{movie_path}: {n} x {old!r} -> {new!r}; SWF {len(swf)} -> {len(new_swf)} B ({sig.decode()}); export {size} B @ {off} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:6])
