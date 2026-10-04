"""
Minimal DDS writer: DXT1 or DXT5, full mip chain, from an RGB(A) PIL image.

Exists because UPK Explorer only imports block-compressed DDS (it rejects
uncompressed: "Unsupported dds pixel format. Flags: 40, FourCC:") and
Pillow's own DXT1 encoder heap-faults on this machine. The encoder here is
the plain min/max-endpoint scheme; ideal for masks and fine for anything
else at these sizes.

Usage:  python dds_write.py <in.png> <out.dds> [DXT1|DXT5] [size]
"""
import struct
import sys

import numpy as np
from PIL import Image


def _rgb565(r, g, b):
    return ((int(r) >> 3) << 11) | ((int(g) >> 2) << 5) | (int(b) >> 3)


def _encode_dxt1_block(px):
    """px: (16, 3) uint8. Returns 8 bytes."""
    lum = px[:, 0].astype(int) * 299 + px[:, 1].astype(int) * 587 + px[:, 2].astype(int) * 114
    hi, lo = px[int(np.argmax(lum))], px[int(np.argmin(lum))]
    c0, c1 = _rgb565(*hi), _rgb565(*lo)
    if c0 == c1:
        return struct.pack("<HHI", c0, c1, 0)
    if c0 < c1:
        c0, c1 = c1, c0
        hi, lo = lo, hi
    # 4-colour mode: c0, c1, 2/3c0+1/3c1, 1/3c0+2/3c1
    palette = np.array([hi, lo, (2 * hi.astype(int) + lo) // 3, (hi.astype(int) + 2 * lo) // 3], dtype=int)
    d = ((px[:, None, :].astype(int) - palette[None, :, :]) ** 2).sum(axis=2)
    idx = d.argmin(axis=1)
    bits = 0
    for i in range(16):
        bits |= int(idx[i]) << (2 * i)
    return struct.pack("<HHI", c0, c1, bits)


def _encode_dxt5_alpha_block(a):
    """a: (16,) uint8. Returns 8 bytes (explicit 8-level interpolated alpha)."""
    a0, a1 = int(a.max()), int(a.min())
    if a0 == a1:
        return struct.pack("<BB", a0, a1) + b"\0" * 6
    pal = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    idx = [min(range(8), key=lambda k: abs(pal[k] - int(v))) for v in a]
    bits = 0
    for i in range(16):
        bits |= idx[i] << (3 * i)
    return struct.pack("<BB", a0, a1) + bits.to_bytes(6, "little")


def encode_level(img, fmt):
    arr = np.asarray(img.convert("RGBA"))
    h, w = arr.shape[:2]
    out = bytearray()
    for by in range(0, h, 4):
        for bx in range(0, w, 4):
            block = arr[by: by + 4, bx: bx + 4]
            if block.shape[0] < 4 or block.shape[1] < 4:
                pad = np.zeros((4, 4, 4), np.uint8)
                pad[: block.shape[0], : block.shape[1]] = block
                block = pad
            px = block.reshape(16, 4)
            if fmt == "DXT5":
                out += _encode_dxt5_alpha_block(px[:, 3])
            out += _encode_dxt1_block(px[:, :3])
    return bytes(out)


def write_dds(img, path, fmt="DXT1"):
    w, h = img.size
    levels = []
    cur = img
    while True:
        levels.append(cur)
        if cur.size[0] <= 1 and cur.size[1] <= 1:
            break
        cur = cur.resize((max(1, cur.size[0] // 2), max(1, cur.size[1] // 2)), Image.BOX)
    block = 8 if fmt == "DXT1" else 16
    linear = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * block
    # DDS_HEADER
    flags = 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000  # caps, height, width, pixelformat, mipmapcount, linearsize
    pf = struct.pack("<II4sIIIII", 32, 0x4, fmt.encode("ascii"), 0, 0, 0, 0, 0)
    caps = 0x1000 | 0x400000 | 0x8  # texture, mipmap, complex
    header = struct.pack("<4sIIIIIII", b"DDS ", 124, flags, h, w, linear, 0, len(levels)) + b"\0" * 44 + pf + struct.pack("<IIIII", caps, 0, 0, 0, 0)
    with open(path, "wb") as fh:
        fh.write(header)
        for lv in levels:
            fh.write(encode_level(lv, fmt))
    return len(levels)


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    fmt = sys.argv[3].upper() if len(sys.argv) > 3 else "DXT1"
    img = Image.open(src).convert("RGBA")
    if len(sys.argv) > 4:
        n = int(sys.argv[4])
        img = img.resize((n, n), Image.NEAREST if n > img.size[0] else Image.BOX)
    mips = write_dds(img, dst, fmt)
    print(f"{dst}: {fmt} {img.size[0]}x{img.size[1]} {mips} mips")
