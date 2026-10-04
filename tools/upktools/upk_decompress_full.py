"""Decompress a fully compressed UE3 package (the form the Pre-Sequel's Startup.upk uses).

upk_decompress.py handles the usual layout, a readable summary whose compression chunk table points
at LZO blocks. The Pre-Sequel's biggest packages use the other one: no readable summary at all, the
whole file is a header and a chunk table followed by LZO blocks, and every tool that tries to parse
a summary out of it reads a garbage offset and asks for more bytes than the file has, which is what
Startup.upk does to upk_decompress.py and upk_grep_names.py alike.

    tag        u32   0x9E2A83C1
    blockSize  u32   131072 for these
    compressed u32   the payload, so the file minus this header and the table below it
    uncompressed u32 what it becomes
    chunks     (u32 compressed, u32 uncompressed) until they account for the whole thing
    then the blocks back to back, each LZO, in chunk-table order

    python upk_decompress_full.py <in.upk> <out.upk>
"""
import os
import struct
import sys

import lzo

TAG = 0x9E2A83C1
# PackageFlags bit that says "this file is stored fully compressed". It sits inside the compressed
# payload, so decompressing leaves it set and the engine then takes the fully compressed load path
# on a file that is no longer compressed, which kills Borderlands 2 before it writes a line of log
# (measured 2026-09-22: every fully compressed package in both games has it, no other package does).
PKG_STORE_FULLY_COMPRESSED = 0x04000000


def is_fully_compressed(path: str) -> bool:
    with open(path, "rb") as fh:
        head = fh.read(16)
    if len(head) < 16 or struct.unpack_from("<I", head, 0)[0] != TAG:
        return False
    block, comp, unc = struct.unpack_from("<III", head, 4)
    # a normal package has the file version here, not a power-of-two block size
    if block not in (0x10000, 0x20000, 0x40000) or unc <= comp:
        return False
    chunks = -(-unc // block)
    return 16 + chunks * 8 + comp == os.path.getsize(path)


def _clear_fully_compressed(out: bytearray) -> bool:
    """Clear the flag in the decompressed summary, so what we write is a package the engine can load."""
    p = 12                                                    # tag, file version, licensee, header size
    n = struct.unpack_from("<i", out, p)[0]                   # folder name, an FString
    p += 4 + (-2 * n if n < 0 else n)
    flags, = struct.unpack_from("<I", out, p)
    if not flags & PKG_STORE_FULLY_COMPRESSED:
        return False
    struct.pack_into("<I", out, p, flags & ~PKG_STORE_FULLY_COMPRESSED)
    return True


def decompress(path: str) -> bytes:
    data = open(path, "rb").read()
    tag, block, comp, unc = struct.unpack_from("<IIII", data, 0)
    assert tag == TAG, "not a UE3 package"
    chunks, p, total = [], 16, 0
    while total < unc:
        c, u = struct.unpack_from("<II", data, p)
        p += 8
        chunks.append((c, u))
        total += u
    assert total == unc, f"chunk table covers {total}, header says {unc}"
    assert p + comp == len(data), f"payload starts at {p} + {comp} bytes, file is {len(data)}"
    out = bytearray()
    for c, u in chunks:
        blob = data[p:p + c]
        p += c
        out += lzo.decompress(blob, False, u)      # as the engine does: every chunk, no raw case
    assert len(out) == unc, f"decompressed to {len(out)}, expected {unc}"
    _clear_fully_compressed(out)
    return bytes(out)


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    if not is_fully_compressed(src):
        raise SystemExit(f"{src} is not fully compressed; use upk_decompress.py")
    out = decompress(src)
    with open(dst, "wb") as fh:
        fh.write(out)
    print(f"{src}: {os.path.getsize(src)} -> {len(out)} bytes; wrote {dst}")
