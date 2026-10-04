"""
Find which (LZO-compressed, cooked) packages of a game carry given names in their name tables.

    python upk_grep_names.py <game root> <name> [<name> ...]

Reads only the summary and the compressed chunks that cover the name table (python-lzo),
so a whole BL2 install scans in a minute; use it to find where an object is cooked before
decompressing that one package. Uncompressed packages are read directly.

A fully compressed package has no readable summary at all, so there is no chunk table to seek
with: those go through upk_decompress_full, which inflates the whole file. Both games keep their
script packages and their Startup that way, and before this they came back as "??" with a bogus
buffer length, which reads like a broken tool rather than a package it cannot open.
"""
import os, struct, sys
import lzo

import upk_decompress_full as full

TAG = 0x9E2A83C1


def fstring(t, p):
    n, = struct.unpack_from("<i", t, p); p += 4
    if n < 0:
        s = t[p:p - 2 * n].decode("utf-16-le", "replace").rstrip("\0"); p -= 2 * n
    else:
        s = t[p:p + n].decode("latin-1").rstrip("\0"); p += n
    return s, p


def names_of(path):
    if full.is_fully_compressed(path):
        t = full.decompress(path)
        p = 12
        _, p = fstring(t, p)
        nc, no = struct.unpack_from("<ii", t, p + 4)
        return read_names(t, nc, no)
    with open(path, "rb") as f:
        t = f.read(64 * 1024)
        if len(t) < 32 or struct.unpack_from("<I", t, 0)[0] != TAG:
            return None
        p = 12
        _, p = fstring(t, p)
        (flags, nc, no, ec, eo, ic, io, do, go, igc, egc, thumb) = struct.unpack_from("<IiiiIiIIIiiI", t, p); p += 48
        p += 16                                                   # package guid
        gens, = struct.unpack_from("<i", t, p); p += 4 + 12 * gens
        p += 8                                                    # engine, cooker version
        cflags, nchunks = struct.unpack_from("<Ii", t, p); p += 8
        chunks = [struct.unpack_from("<iiii", t, p + 16 * k) for k in range(nchunks)]
        need_end = no
        # name table length is unknown before reading; the export table follows it in cooked files
        end = min(x for x in (eo, io) if x > no) if any(x > no for x in (eo, io)) else no + (1 << 20)
        if not chunks:
            f.seek(0); t = f.read(end + 4096)
            return read_names(t, nc, no)
        buf = bytearray(end + 4096)
        for uo, us, co, cs in chunks:
            if uo + us <= no or uo >= end:
                continue
            f.seek(co); c = f.read(cs)
            q = 16                                                # FCompressedChunkHeader: tag, blocksize, comp, uncomp
            tag, bsz, csum, usum = struct.unpack_from("<IIII", c, 0)
            nblk = (usum + bsz - 1) // bsz
            blocks = [struct.unpack_from("<II", c, q + 8 * k) for k in range(nblk)]
            q += 8 * nblk
            out = bytearray()
            for bcs, bus in blocks:
                out += lzo.decompress(bytes(c[q:q + bcs]), False, bus); q += bcs
            lo = max(uo, 0); hi = min(uo + len(out), len(buf))
            if hi > lo:
                buf[lo:hi] = out[lo - uo:hi - uo]
        return read_names(bytes(buf), nc, no)


def read_names(t, nc, no):
    names = []
    p = no
    for _ in range(nc):
        s, p = fstring(t, p); p += 8
        names.append(s)
    return names


if __name__ == "__main__":
    root, wanted = sys.argv[1], [w.lower() for w in sys.argv[2:]]
    for dp, dn, fn in os.walk(root):
        for f in fn:
            if not f.lower().endswith((".upk", ".umap")):
                continue
            path = os.path.join(dp, f)
            try:
                names = names_of(path)
            except Exception as ex:  # noqa: BLE001
                print(f"?? {path}: {ex!r}"[:160]); continue
            if not names:
                continue
            low = {n.lower() for n in names}
            hits = [w for w in wanted if w in low]
            if hits:
                print(os.path.relpath(path, root), "->", ", ".join(hits))
