"""
GD_Wilhelm_UI.upk rebuilt from a recipe (assets/ui_recipe.json, recorded by tools/wilhelm_ui.py) and its inputs (TPS's
raw DXT mips and the uncompressed movies, made on the player's machine by a delta like every other file). Pure Python,
for the game's interpreter, and byte-identical to what the dev tool makes with PIL: the arithmetic below is Pillow's
(11.x: Resample.c's fixed-point two-pass resampler on premultiplied RGBa, Convert.c's rgbA <-> rgba, AlphaComposite.c)
and texture2ddecoder's BC1/BC3 decoder; tools/delta_make.py checks the result against the dev-built package.

    build(blob, recipe) -> package bytes

Image steps (each on RGBA bytes): decode {"src": [off, len] of blob, "fmt", "w", "h"}, then "ops":
    ["rehue", shift]                      every pixel's hue + shift (colorsys), as wilhelm_ui.rehue
    ["crop", x0, y0, x1, y1]
    ["resize", w, h, "lanczos"|"bicubic"] PIL's Image.resize on an RGBA image
    ["place", W, H, x, y]                 a transparent WxH image with this one alpha-composited at (x, y)
"""
import math
import struct
import zlib

try:
    from . import pace as _pace
except ImportError:                                   # dev tools import this as a plain module
    import pace as _pace
try:
    from . import uipkg
except ImportError:
    import uipkg

PRECISION_BITS = 32 - 8 - 2


# --- texture2ddecoder's BC1 / BC3 -----------------------------------------------------------------------------------
def _bc1_colors(q0: int, q1: int, alpha_mode: bool):
    def rgb565(d):
        return ((d >> 8 & 0xF8) | (d >> 13), (d >> 3 & 0xFC) | (d >> 9 & 3), ((d << 3) | (d >> 2 & 7)) & 0xFF)
    r0, g0, b0 = rgb565(q0)
    r1, g1, b1 = rgb565(q1)
    c = [(r0, g0, b0), (r1, g1, b1)]
    if q0 > q1 or not alpha_mode:
        c.append(((r0 * 2 + r1) // 3, (g0 * 2 + g1) // 3, (b0 * 2 + b1) // 3))
        c.append(((r0 + r1 * 2) // 3, (g0 + g1 * 2) // 3, (b0 + b1 * 2) // 3))
    else:
        c.append(((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2))
        c.append((0, 0, 0))
    return c


def _bc3_alphas(a0: int, a1: int):
    if a0 > a1:
        return [a0, a1] + [(a0 * (7 - i) + a1 * i) // 7 for i in range(1, 7)]
    return [a0, a1] + [(a0 * (5 - i) + a1 * i) // 5 for i in range(1, 5)] + [0, 255]


def decode(data: bytes, w: int, h: int, fmt: str, bc1_alpha_mode: bool = True) -> bytearray:
    """RGBA bytes of a top mip."""
    if fmt == "PF_A8R8G8B8":
        out = bytearray(data[:w * h * 4])
        out[0::4], out[2::4] = data[2:w * h * 4:4], data[0:w * h * 4:4]
        return out
    if fmt not in ("PF_DXT1", "PF_DXT5"):
        raise ValueError(f"texture format {fmt} not handled")
    out = bytearray(w * h * 4)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    size = 16 if fmt == "PF_DXT5" else 8
    p = 0
    for by in range(bh):
        _pace.checkpoint()
        for bx in range(bw):
            blk = data[p:p + size]
            p += size
            col = blk[8:] if size == 16 else blk
            q0, q1, bits = struct.unpack_from("<HHI", col, 0)
            c = _bc1_colors(q0, q1, bc1_alpha_mode)
            if size == 16:
                al = _bc3_alphas(blk[0], blk[1])
                abits = int.from_bytes(blk[2:8], "little")
            for i in range(16):
                x, y = bx * 4 + (i & 3), by * 4 + (i >> 2)
                r, g, b = c[(bits >> (2 * i)) & 3]
                a = al[(abits >> (3 * i)) & 7] if size == 16 else 255
                if x < w and y < h:
                    o = 4 * (y * w + x)
                    out[o:o + 4] = bytes((r, g, b, a))
    return out


# --- Pillow's resampling --------------------------------------------------------------------------------------------
def _sinc(x: float) -> float:
    if x == 0.0:
        return 1.0
    x = x * math.pi
    return math.sin(x) / x


def _lanczos(x: float) -> float:
    if -3.0 <= x < 3.0:
        return _sinc(x) * _sinc(x / 3)
    return 0.0


def _bicubic(x: float) -> float:
    a = -0.5
    if x < 0.0:
        x = -x
    if x < 1.0:
        return ((a + 2.0) * x - (a + 3.0)) * x * x + 1
    if x < 2.0:
        return (((x - 5) * x + 8) * x - 4) * a
    return 0.0


FILTERS = {"lanczos": (_lanczos, 3.0), "bicubic": (_bicubic, 2.0)}


def _coeffs(in_size: int, out_size: int, name: str):
    """[(xmin, [int coefficients])] per output pixel: precompute_coeffs + normalize_coeffs_8bpc."""
    fn, fsupport = FILTERS[name]
    scale = filterscale = in_size / out_size
    if filterscale < 1.0:
        filterscale = 1.0
    support = fsupport * filterscale
    out = []
    for xx in range(out_size):
        center = (xx + 0.5) * scale
        ww = 0.0
        ss = 1.0 / filterscale
        xmin = int(center - support + 0.5)
        if xmin < 0:
            xmin = 0
        xmax = int(center + support + 0.5)
        if xmax > in_size:
            xmax = in_size
        xmax -= xmin
        k = []
        for x in range(xmax):
            wgt = fn((x + xmin - center + 0.5) * ss)
            k.append(wgt)
            ww += wgt
        if ww != 0.0:
            k = [v / ww for v in k]
        ik = [int(-0.5 + v * (1 << PRECISION_BITS)) if v < 0 else int(0.5 + v * (1 << PRECISION_BITS)) for v in k]
        out.append((xmin, ik))
    return out


def _clip8(v: int) -> int:
    v >>= PRECISION_BITS
    return 0 if v < 0 else 255 if v > 255 else v


def _premultiply(px: bytes) -> bytearray:
    """Convert.c rgbA2rgba: MULDIV255(c, a)."""
    out = bytearray(px)
    for i in range(0, len(px), 4):
        if not i & 0x3FFF:
            _pace.checkpoint()
        a = px[i + 3]
        if a != 255:
            for j in range(3):
                t = px[i + j] * a + 128
                out[i + j] = ((t >> 8) + t) >> 8
    return out


def _unpremultiply(px: bytes) -> bytearray:
    """Convert.c rgba2rgbA."""
    out = bytearray(px)
    for i in range(0, len(px), 4):
        if not i & 0x3FFF:
            _pace.checkpoint()
        a = px[i + 3]
        if a != 255 and a != 0:
            for j in range(3):
                v = (255 * px[i + j]) // a
                out[i + j] = 255 if v > 255 else v
    return out


def resize(px: bytes, w: int, h: int, nw: int, nh: int, name: str) -> bytearray:
    """Image.resize((nw, nh), filter) of an RGBA image: through RGBa, horizontal pass then vertical, as ImagingResample."""
    if (nw, nh) == (w, h):
        return bytearray(px)
    cur = _premultiply(px)
    vert = _coeffs(h, nh, name)
    ybox_first = vert[0][0]
    ybox_last = vert[-1][0] + len(vert[-1][1])
    cw, ch = w, h
    if nw != w:
        horiz = _coeffs(w, nw, name)
        rows = ybox_last - ybox_first
        tmp = bytearray(nw * rows * 4)
        half = 1 << (PRECISION_BITS - 1)
        for yy in range(rows):
            _pace.checkpoint()
            base = (yy + ybox_first) * w * 4
            for xx, (xmin, k) in enumerate(horiz):
                s0 = s1 = s2 = s3 = half
                q = base + xmin * 4
                for kv in k:
                    s0 += cur[q] * kv
                    s1 += cur[q + 1] * kv
                    s2 += cur[q + 2] * kv
                    s3 += cur[q + 3] * kv
                    q += 4
                o = (yy * nw + xx) * 4
                tmp[o] = _clip8(s0)
                tmp[o + 1] = _clip8(s1)
                tmp[o + 2] = _clip8(s2)
                tmp[o + 3] = _clip8(s3)
        cur, cw, ch = tmp, nw, rows
        vert = [(ymin - ybox_first, k) for ymin, k in vert]
    if nh != h:
        out = bytearray(cw * nh * 4)
        half = 1 << (PRECISION_BITS - 1)
        row = cw * 4
        for yy, (ymin, k) in enumerate(vert):
            _pace.checkpoint()
            for xx in range(cw):
                s0 = s1 = s2 = s3 = half
                q = ymin * row + xx * 4
                for kv in k:
                    s0 += cur[q] * kv
                    s1 += cur[q + 1] * kv
                    s2 += cur[q + 2] * kv
                    s3 += cur[q + 3] * kv
                    q += row
                o = (yy * cw + xx) * 4
                out[o] = _clip8(s0)
                out[o + 1] = _clip8(s1)
                out[o + 2] = _clip8(s2)
                out[o + 3] = _clip8(s3)
        cur, ch = out, nh
    if (cw, ch) != (nw, nh):
        raise ValueError(f"resize produced {cw}x{ch}, expected {nw}x{nh}")
    return _unpremultiply(cur)


def crop(px: bytes, w: int, x0: int, y0: int, x1: int, y1: int) -> bytearray:
    out = bytearray()
    for y in range(y0, y1):
        out += px[(y * w + x0) * 4:(y * w + x1) * 4]
    return out


def place(px: bytes, w: int, h: int, cw: int, ch: int, x: int, y: int) -> bytearray:
    """Image.new("RGBA", (cw, ch), 0) then alpha_composite(this, (x, y)) (AlphaComposite.c, 7 bits of precision)."""
    out = bytearray(cw * ch * 4)
    for yy in range(h):
        _pace.checkpoint()
        ty = y + yy
        if not 0 <= ty < ch:
            continue
        for xx in range(w):
            tx = x + xx
            if not 0 <= tx < cw:
                continue
            i, o = (yy * w + xx) * 4, (ty * cw + tx) * 4
            sr, sg, sb, sa = px[i:i + 4]
            if sa == 0:
                continue                      # the destination stays as it is: transparent black
            dr, dg, db, da = out[o:o + 4]
            blend = da * (255 - sa)
            outa255 = sa * 255 + blend
            coef1 = sa * 255 * 255 * (1 << 7) // outa255
            coef2 = 255 * (1 << 7) - coef1
            res = []
            for s, d in ((sr, dr), (sg, dg), (sb, db)):
                t = s * coef1 + d * coef2 + (0x80 << 7)
                res.append((((t >> 8) + t) >> 8) >> 7)
            t = outa255 + 0x80
            res.append(((t >> 8) + t) >> 8)
            out[o:o + 4] = bytes(res)
    return out


# --- colorsys (Python's, copied so the arithmetic cannot change with the interpreter) ------------------------------------
def _rgb_to_hsv(r, g, b):
    maxc = max(r, g, b)
    minc = min(r, g, b)
    rangec = (maxc - minc)
    v = maxc
    if minc == maxc:
        return 0.0, 0.0, v
    s = rangec / maxc
    rc = (maxc - r) / rangec
    gc = (maxc - g) / rangec
    bc = (maxc - b) / rangec
    if r == maxc:
        h = bc - gc
    elif g == maxc:
        h = 2.0 + rc - bc
    else:
        h = 4.0 + gc - rc
    h = (h / 6.0) % 1.0
    return h, s, v


def _hsv_to_rgb(h, s, v):
    if s == 0.0:
        return v, v, v
    i = int(h * 6.0)
    f = (h * 6.0) - i
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    i = i % 6
    return ((v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q))[i]


def rehue(px: bytes, shift: float) -> bytearray:
    out = bytearray(px)
    for i in range(0, len(px), 4):
        h, s, v = _rgb_to_hsv(px[i] / 255, px[i + 1] / 255, px[i + 2] / 255)
        r2, g2, b2 = _hsv_to_rgb((h + shift) % 1.0, s, v)
        out[i], out[i + 1], out[i + 2] = round(r2 * 255), round(g2 * 255), round(b2 * 255)
    return out


# --- the package ---------------------------------------------------------------------------------------------------------
def image(blob: bytes, rec: dict) -> tuple:
    """(w, h, RGBA) of one recorded image."""
    off, n = rec["src"]
    w, h = rec["w"], rec["h"]
    px = decode(blob[off:off + n], w, h, rec["fmt"])
    for op in rec["ops"]:
        kind = op[0]
        if kind == "rehue":
            px = rehue(px, op[1])
        elif kind == "crop":
            x0, y0, x1, y1 = op[1:5]
            px, w, h = crop(px, w, x0, y0, x1, y1), x1 - x0, y1 - y0
        elif kind == "resize":
            px, w, h = resize(px, w, h, op[1], op[2], op[3]), op[1], op[2]
        elif kind == "place":
            px, w, h = place(px, w, h, op[1], op[2], op[3], op[4]), op[1], op[2]
        else:
            raise ValueError(f"unknown image step {kind}")
    return w, h, bytes(px)


def zlib_stored(data: bytes) -> bytes:
    """A zlib stream of stored (uncompressed) deflate blocks: the same bytes on every machine. zlib.compress cannot be
    used here: the game's Python 3.14 is built with zlib-ng on Windows, whose output differs from the developer's zlib
    for the same level (GFx inflates either)."""
    out = bytearray(b"\x78\x01")
    n = len(data)
    p = 0
    while True:
        k = min(65535, n - p)
        final = p + k >= n
        out += bytes([1 if final else 0]) + struct.pack("<HH", k, k ^ 0xFFFF) + data[p:p + k]
        p += k
        if final:
            break
    return bytes(out + struct.pack(">I", zlib.adler32(data) & 0xFFFFFFFF))


def movie_bytes(version: int, body: bytes, compressed: bool) -> bytes:
    """A GFx movie: "CFX" + version + full length + zlib_stored(body), or "GFX" + ... + body."""
    if compressed:
        return b"CFX" + bytes([version]) + struct.pack("<I", 8 + len(body)) + zlib_stored(body)
    return b"GFX" + bytes([version]) + struct.pack("<I", 8 + len(body)) + body


def movie(blob: bytes, rec: dict) -> bytes:
    off, n = rec["body"]
    return movie_bytes(rec["version"], blob[off:off + n], rec["compress"])


def build(blob: bytes, recipe: dict) -> bytes:
    movies = []
    for m in recipe["movies"]:
        pages = []
        for t in m["textures"]:
            w, h, px = image(blob, t["img"])
            if (w, h) != (t["w"], t["h"]):
                raise ValueError(f"{t['name']}: the recipe made {w}x{h}, expected {t['w']}x{t['h']}")
            pages.append((t["name"], w, h, px))
        movies.append((m["name"], movie(blob, m["swf"]), pages))
    return uipkg.package_bytes(movies, recipe["package"], recipe["file"])
