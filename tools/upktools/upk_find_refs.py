"""
Which objects of a cooked package reference objects whose path starts with a prefix.

    python upk_find_refs.py <prefix> <package.upk> [<package.upk> ...]

Compressed packages are inflated in memory (nothing written). Every import/export whose path starts
with <prefix> is a target; every export's serialised bytes are scanned for the target's int32 object
index (byte-wise: tagged properties are not aligned), and hits are printed as
    <package>  <target path>  <-  <referencing export path> (<class>)
Written 2026-09-16 to find what drops each GD_CustomItemPools_MainGame.Rewards.* customization pool
(the per-map seek-free files carry the enemy pools / missions / chests that use them).
"""
import os
import struct
import sys

import lzo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_decompress import TAG, decompressed_summary, fstring_len  # noqa: E402

CLASSES_SKIP = {"Package", "ObjectReferencer", "GuidCache", "ShaderCache", "Level", "World", "ObjectRedirector"}


def inflate(path):
    t = open(path, "rb").read()
    if struct.unpack_from("<I", t, 0)[0] != TAG:
        raise ValueError("not a package")
    bsz, csz, usz = struct.unpack_from("<III", t, 4)
    if bsz == 0x20000 and csz == len(t) - 16 - 8 * ((usz + bsz - 1) // bsz):
        # a whole-file compressed package (BL2's Startup.upk, WillowGame.upk, ... with an
        # .uncompressed_size sidecar): one FCompressedChunk, then an ordinary package inside
        nblk = (usz + bsz - 1) // bsz
        q = 16 + 8 * nblk
        out = bytearray()
        for k in range(nblk):
            bcs, bus = struct.unpack_from("<II", t, 16 + 8 * k)
            out += lzo.decompress(bytes(t[q:q + bcs]), False, bus)
            q += bcs
        t = bytes(out)
    p = fstring_len(t, 12)
    p += 48 + 16
    gens, = struct.unpack_from("<i", t, p); p += 4 + 12 * gens
    p += 8
    cflags_pos = p
    cflags, nchunks = struct.unpack_from("<Ii", t, p); p += 8
    chunks = [struct.unpack_from("<iiii", t, p + 16 * k) for k in range(nchunks)]
    if not chunks or cflags == 0:
        return t
    total = max(uo + us for uo, us, co, cs in chunks)
    out = bytearray(total)
    header_end = min(uo for uo, us, co, cs in chunks)
    out[:header_end] = decompressed_summary(t, cflags_pos, nchunks, header_end)
    for uo, us, co, cs in chunks:
        c = t[co:co + cs]
        tag, bsz, csum, usum = struct.unpack_from("<IIII", c, 0)
        nblk = (usum + bsz - 1) // bsz
        q = 16 + 8 * nblk
        buf = bytearray()
        for k in range(nblk):
            bcs, bus = struct.unpack_from("<II", c, 16 + 8 * k)
            buf += lzo.decompress(bytes(c[q:q + bcs]), False, bus)
            q += bcs
        out[uo:uo + us] = buf
    return bytes(out)


class Tables:
    def __init__(self, b):
        pos = fstring_len(b, 12)
        (self.flags, nc, no, ec, eo, ic, io) = struct.unpack_from("<IiiiIiI", b, pos)
        self.names = []
        p = no
        for _ in range(nc):
            n, = struct.unpack_from("<i", b, p)
            s = b[p + 4:p + 4 + n - 1].decode("latin-1") if n > 0 else b[p + 4:p + 4 - 2 * n - 2].decode("utf-16-le")
            p = fstring_len(b, p) + 8
            self.names.append(s)
        self.imports = []
        p = io
        for _ in range(ic):
            cls_i, _, outer, ni, nn = struct.unpack_from("<iiiii", b, p + 8)
            self.imports.append((self.names[cls_i], outer, self.names[ni] + (f"_{nn - 1}" if nn else "")))
            p += 28
        self.exports = []
        p = eo
        for _ in range(ec):
            cls, sup, outer, ni, nn, arch, _, _, size, off = struct.unpack_from("<iiiiiiiiii", b, p)
            net, = struct.unpack_from("<i", b, p + 44)
            self.exports.append((cls, outer, self.names[ni] + (f"_{nn - 1}" if nn else ""), size, off))
            p += 48 + 4 * net + 16 + 4

    def path(self, index):
        parts, guard = [], 0
        while index and guard < 32:
            guard += 1
            if index > 0:
                cls, outer, name, _, _ = self.exports[index - 1]
                parts.append(name); index = outer
            else:
                cls, outer, name = self.imports[-index - 1]
                parts.append(name); index = outer
        return ".".join(reversed(parts))

    def cls(self, index):
        if index > 0:
            c = self.exports[index - 1][0]
            return self.path(c).split(".")[-1] if c else "Class"
        return self.imports[-index - 1][2]


def main(prefix, files, only_gd=True):
    for f in files:
        try:
            b = inflate(f)
        except Exception as ex:
            print(f"?? {f}: {ex!r}")
            continue
        t = Tables(b)
        targets = {}
        for i in range(len(t.imports)):
            p = t.path(-i - 1)
            if p.startswith(prefix):
                targets[-i - 1] = p
        for i in range(len(t.exports)):
            p = t.path(i + 1)
            if p.startswith(prefix):
                targets[i + 1] = p
        if not targets:
            continue
        pats = {struct.pack("<i", k): v for k, v in targets.items()}
        for i, (cls, outer, name, size, off) in enumerate(t.exports):
            c = t.cls(cls) if cls else "Class"
            if c in CLASSES_SKIP or size < 8:
                continue
            if only_gd and not t.path(i + 1)[:3].lower() == "gd_":
                continue
            data = b[off:off + size]
            for pat, tp in pats.items():
                if pat in data:
                    print(f"{os.path.basename(f)}\t{tp}\t<-\t{t.path(i + 1)} ({c})")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
