"""
Rewrite a package's name / import / export tables at the end of the file (the "tables-at-EOF"
layout the copy / add-name / add-import tools require) without touching anything else; the
part of digijack_shadercache.py that is not about the streaming package's shader cache.

    python upk_relayout.py <in.upk> <out.upk>

Written 2026-09-16 for the class-mod-style builds of Jack's head/skin customization packages
(CD_Doppelganger_*_SF), which carry no SeekFreeShaderCache and must not get one.
"""
import struct
import sys

from digijack_shadercache import Package, _generations_pos


def relayout(src: str, out_path: str) -> None:
    dst = Package(src)
    names = bytearray()
    for s_, fl in dst.names:
        enc = s_.encode("latin-1") + bytes(1)
        names += struct.pack("<i", len(enc)) + enc + fl
    imports = b"".join(dst.imports)
    exports = b"".join(dst.export_raw)
    header_end = dst.header_size
    out = bytearray(dst.buf)
    name_off = len(out); out += names
    import_off = len(out); out += imports
    export_off = len(out); out += exports
    depends_off = dst.depends_off if dst.summary_pos < dst.depends_off < header_end else header_end - 4
    out[depends_off:header_end] = bytes(header_end - depends_off)
    struct.pack_into("<IiiiIiII", out, dst.summary_pos, dst.flags, len(dst.names), name_off, len(dst.export_raw), export_off,
                     len(dst.imports), import_off, depends_off)
    gen_pos = _generations_pos(dst)
    gcount, = struct.unpack_from("<i", out, gen_pos)
    if 0 < gcount < 64:
        struct.pack_into("<ii", out, gen_pos + 4 + 12 * (gcount - 1), len(dst.export_raw), len(dst.names))
    open(out_path, "wb").write(bytes(out))
    print(f"wrote {out_path}: tables at EOF (names {name_off}, imports {import_off}, exports {export_off}); {len(out)} B")


if __name__ == "__main__":
    relayout(sys.argv[1], sys.argv[2])
