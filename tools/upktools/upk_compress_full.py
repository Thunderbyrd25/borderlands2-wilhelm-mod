"""Write a package back into the fully compressed form, the inverse of upk_decompress_full.py.

Measured 2026-09-22: Borderlands 2 will not load Startup.upk decompressed. A stock Startup, merely
decompressed and with nothing else changed, crashes the game before it writes a line of log, exactly
as our modified one did, so this is the form the engine wants rather than anything we did to the
package. The eleven files that ship this way (Startup, the script packages, Startup_LOC_INT) have to
go back the same way after editing.

    python upk_compress_full.py <in.upk> <out.upk> [--block 131072] [--verify]

The layout written, matching what the decompressor reads:

    tag        u32   0x9E2A83C1
    blockSize  u32   the uncompressed size of every block but the last
    compressed u32   the payload, so the file minus this header and the table below it
    uncompressed u32 the whole decompressed package
    chunks     (u32 compressed, u32 uncompressed) per block
    then the LZO blocks back to back, in order

PKG_STORE_FULLY_COMPRESSED goes back into the package flags before compressing, because the engine
reads it out of the decompressed summary to decide how to open the file, and the decompressor clears
it so that its own output is loadable. Every block is stored as an LZO stream, including the ones LZO
makes bigger, because the engine decompresses each chunk unconditionally and has no raw case.
"""
import os
import struct
import sys

import lzo

from upk_decompress_full import PKG_STORE_FULLY_COMPRESSED, TAG, decompress

BLOCK = 131072


def _set_fully_compressed(data: bytearray) -> None:
    p = 12                                                    # tag, file version, licensee, header size
    n = struct.unpack_from("<i", data, p)[0]                  # folder name, an FString
    p += 4 + (-2 * n if n < 0 else n)
    flags, = struct.unpack_from("<I", data, p)
    struct.pack_into("<I", data, p, flags | PKG_STORE_FULLY_COMPRESSED)


def compress(raw: bytes, block: int = BLOCK) -> bytes:
    data = bytearray(raw)
    assert struct.unpack_from("<I", data, 0)[0] == TAG, "not a UE3 package"
    _set_fully_compressed(data)
    blocks = []
    for off in range(0, len(data), block):
        chunk = bytes(data[off:off + block])
        # ALWAYS store the LZO stream, even on the blocks where it comes out bigger than the input.
        # The engine LZO-decodes every chunk in the table unconditionally: there is no "stored raw"
        # case for it to notice, so a raw block is fed to the decompressor as if it were compressed
        # and the package turns to noise a few megabytes in. Gearbox's own Startup.upk settles it -
        # its largest compressed chunk is 131592 bytes against a 131072 block, i.e. an expanded
        # stream kept as a stream. Storing 42 of 459 blocks raw is what made every edited Startup
        # die with "Bad name index" before the log reached FaceFX (2026-09-23).
        blocks.append(lzo.compress(chunk, 1, False))
    payload = b"".join(blocks)
    head = struct.pack("<IIII", TAG, block, len(payload), len(data))
    table = b"".join(struct.pack("<II", len(b), min(block, len(data) - i * block))
                     for i, b in enumerate(blocks))
    return head + table + payload


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    block = int(sys.argv[sys.argv.index("--block") + 1]) if "--block" in sys.argv else BLOCK
    raw = open(src, "rb").read()
    out = compress(raw, block)
    with open(dst, "wb") as fh:
        fh.write(out)
    print(f"{src}: {len(raw)} -> {len(out)} bytes ({100 * len(out) // len(raw)}%); wrote {dst}")
    if "--verify" in sys.argv:
        back = bytearray(decompress(dst))
        _set_fully_compressed(back)                           # the decompressor clears it on the way out
        want = bytearray(raw)
        _set_fully_compressed(want)
        print("round trip:", "identical" if bytes(back) == bytes(want) else "DIFFERS")
