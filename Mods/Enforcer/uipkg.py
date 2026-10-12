"""
GD_Wilhelm_UI.upk's writer: a package of SwfMovies and the uncompressed Texture2D pages they load by file name, laid out
the way BL2 loads it. Vendored from the Extra Skill Trees mod's bl3build.py (package_bytes and what it needs; 2026-10-12)
so this repo no longer reads another repo's working tree: tools/wilhelm_ui.py builds the dev package with it, and the
player's builder (uirecipe.py) the same bytes. Pure Python (the game's interpreter has no extension modules).

    package_bytes(movies, package, file) -> bytes      movies: [(object name, movie bytes, [(texture name, w, h, RGBA)])]
    verify(data, movies, package) -> [lines]           re-read the package; raises ValueError when it is not as written
"""
import re
import struct
import uuid

try:
    from . import pace as _pace
except ImportError:                                   # dev tools import this as a plain module
    import pace as _pace

NAMESPACE = uuid.UUID("3b1e6c52-8f0d-4a7a-9c2e-51d7a0e4b6f3")
PKG_FLAGS = 0x80880009                                              # build_hudslot.py's
ENGINE_VERSION, COOKER_VERSION = 1712560, 134
NAME_FLAGS = bytes([0, 0, 0, 0, 0x10, 0, 7, 0])
FLAGS_PACKAGE = 0x7000400000000
FLAGS_OBJECT = 0xF000400000000                                      # Tex_Crit_1's; the HUD slot's movie
TEX_PRE = bytes.fromhex("6d37b5801b4f3d349d543a999e799abd")
TEX_TAIL = bytes.fromhex("6d37b5801b4f3d349d543a999d799abd")


def _fstring(s: str) -> bytes:
    b = s.encode("latin-1") + b"\0"
    return struct.pack("<i", len(b)) + b


class _Names:
    def __init__(self):
        self.items, self.index = [], {}

    def __call__(self, s):
        if s not in self.index:
            self.index[s] = len(self.items)
            self.items.append(s)
        return struct.pack("<ii", self.index[s], 0)


def _prop_int(n, name, v):
    return n(name) + n("IntProperty") + struct.pack("<ii", 4, 0) + struct.pack("<i", v)


def _prop_bool(n, name, v):
    return n(name) + n("BoolProperty") + struct.pack("<ii", 0, 0) + bytes([int(v)])


def _prop_byte(n, name, enum, v):
    return n(name) + n("ByteProperty") + struct.pack("<ii", 8, 0) + n(enum) + n(v)


# --- mipmaps -------------------------------------------------------------------------------------------------
# The art is drawn at about half its size (BL3's 4K-authored atlases at 63.7% of BL3's units on a 1080p screen), and
# with one mip every screen pixel sampled the full-size page: jagged, grainy edges against BL3's smooth ones (user,
# 2026-10-02). BL2's TEXTUREGROUP_UI asks for mips with linear mip filtering (MipGenSettings TMGS_SimpleAverage), so
# each page carries its chain down to 1x1: 2x2 box averages in premultiplied alpha (most transparent texels are
# black: a straight average darkened every edge), back to straight alpha per level. Pure Python, for the in-game
# build too: whole rows are averaged at once as big integers, byte by byte (SWAR: no carry crosses a byte); only the
# partly transparent texels are visited one by one.
_PARTIAL = re.compile(rb"[\x01-\xfe]")
_ZERO_ELSE_FF = bytes([0] + [255] * 255)
_MASK7F = {}


def _mask7f(size: int) -> int:
    if size not in _MASK7F:
        _MASK7F[size] = int.from_bytes(b"\x7f" * size, "little")
    return _MASK7F[size]


def _premultiplied(rgba: bytes) -> bytes:
    n = len(rgba) // 4
    alpha = rgba[3::4]
    keep = alpha.translate(_ZERO_ELSE_FF)               # RGB of a transparent texel -> 0
    mask = bytearray(len(rgba))
    mask[0::4], mask[1::4], mask[2::4], mask[3::4] = keep, keep, keep, b"\xff" * n
    out = bytearray(len(rgba))
    step = 1 << 18                                      # 256 KiB at a time: a paced build's checkpoint between
    for k in range(0, len(rgba), step):
        _pace.checkpoint()
        piece = rgba[k:k + step]
        out[k:k + len(piece)] = (int.from_bytes(piece, "little") &
                                 int.from_bytes(mask[k:k + step], "little")).to_bytes(len(piece), "little")
    for n, m in enumerate(_PARTIAL.finditer(alpha)):
        if not n & 1023:
            _pace.checkpoint()
        i = m.start()
        a, j = alpha[i], 4 * i
        out[j] = (out[j] * a + 127) // 255
        out[j + 1] = (out[j + 1] * a + 127) // 255
        out[j + 2] = (out[j + 2] * a + 127) // 255
    return bytes(out)


def _straight(px: bytes) -> bytes:
    alpha = px[3::4]
    out = bytearray(px)
    for n, m in enumerate(_PARTIAL.finditer(alpha)):
        if not n & 1023:
            _pace.checkpoint()
        i = m.start()
        a, j = alpha[i], 4 * i
        out[j] = min(255, (px[j] * 255 + a // 2) // a)
        out[j + 1] = min(255, (px[j + 1] * 255 + a // 2) // a)
        out[j + 2] = min(255, (px[j + 2] * 255 + a // 2) // a)
    return bytes(out)


def _half(px: bytes, w: int, h: int):
    """A 2x2 box average (premultiplied in, premultiplied out): rows rounded up, columns down (no drift)."""
    nw, nh, row = max(1, w // 2), max(1, h // 2), 4 * w
    out = bytearray()
    mv, mh = _mask7f(row), _mask7f(4 * nw)
    for y in range(nh):
        _pace.checkpoint()
        r0 = px[2 * y * row:(2 * y + 1) * row]
        r1 = px[(2 * y + 1) * row:(2 * y + 2) * row] if h > 1 else r0
        a, b = int.from_bytes(r0, "little"), int.from_bytes(r1, "little")
        v = ((a | b) - (((a ^ b) >> 1) & mv)).to_bytes(row, "little")
        if w > 1:
            cells = memoryview(v).cast("I")
            e = int.from_bytes(cells[0::2].tobytes(), "little")
            o = int.from_bytes(cells[1::2].tobytes(), "little")
            v = ((e & o) + (((e ^ o) >> 1) & mh)).to_bytes(4 * nw, "little")
        out += v
    return bytes(out), nw, nh


def _mip_chain(w: int, h: int, rgba: bytes) -> list:
    """[(w, h, RGBA)] from the page itself down to 1x1."""
    levels = [(w, h, rgba)]
    cur, cw, ch = _premultiplied(rgba), w, h
    while cw > 1 or ch > 1:
        cur, cw, ch = _half(cur, cw, ch)
        levels.append((cw, ch, _straight(cur)))
    return levels


def _texture_data(n, net_index, name, w, h, rgba, start):
    """A Texture2D's export data, laid out to begin at file offset `start` (the mip payload offsets are absolute):
    the page's whole mip chain inline."""
    levels = _mip_chain(w, h, rgba)
    out = bytearray(struct.pack("<i", net_index))
    out += _prop_int(n, "SizeX", w) + _prop_int(n, "SizeY", h)
    out += _prop_int(n, "OriginalSizeX", w) + _prop_int(n, "OriginalSizeY", h)
    out += _prop_byte(n, "Format", "EPixelFormat", "PF_A8R8G8B8")
    out += _prop_bool(n, "SRGB", False) + _prop_bool(n, "CompressionNone", True) + _prop_bool(n, "NeverStream", True)
    out += _prop_byte(n, "LODGroup", "TextureGroup", "TEXTUREGROUP_UI")
    out += n("None")
    out += TEX_PRE + struct.pack("<i", len(levels))
    for lw, lh, px in levels:
        bgra = bytearray(px)
        bgra[0::4], bgra[2::4] = px[2::4], px[0::4]
        payload_at = start + len(out) + 16
        out += struct.pack("<IiiI", 0, len(bgra), len(bgra), payload_at) + bgra + struct.pack("<ii", lw, lh)
    out += TEX_TAIL + uuid.uuid5(NAMESPACE, name).bytes + struct.pack("<i", 0)
    return bytes(out)


def _movie_data(n, net_index, swf, refs):
    out = bytearray(struct.pack("<i", net_index))
    out += n("RawData") + n("ArrayProperty") + struct.pack("<ii", 4 + len(swf), 0) + struct.pack("<i", len(swf)) + swf
    out += n("References") + n("ArrayProperty") + struct.pack("<ii", 4 + 4 * len(refs), 0)
    out += struct.pack("<i", len(refs)) + b"".join(struct.pack("<i", r) for r in refs)
    out += _prop_bool(n, "bUsesFontlib", True)
    out += n("None")
    return bytes(out)


def _export_entry(n, cls, outer, name, flags, net_counts=(), guid=bytes(16), pkg_flags=0):
    return (struct.pack("<iii", cls, 0, outer) + n(name) + struct.pack("<i", 0) + struct.pack("<Q", flags)
            + struct.pack("<ii", 0, 0) + struct.pack("<I", 1) + struct.pack("<i", len(net_counts))
            + b"".join(struct.pack("<i", c) for c in net_counts) + guid + struct.pack("<I", pkg_flags))


def package_bytes(movies, package: str, file: str) -> bytes:
    """movies: [(object name, BL2 movie bytes, [(texture name, w, h, RGBA)])]."""
    n = _Names()
    for s in ("None", "Core", "Package", "Class", "Engine", "Texture2D", "GFxUI", "SwfMovie", package):
        n(s)
    imp = lambda cp, cn, outer, on: n(cp) + n(cn) + struct.pack("<i", outer) + n(on)  # noqa: E731
    imports = [imp("Core", "Package", 0, "Core"), imp("Core", "Class", -1, "Package"),
               imp("Core", "Package", 0, "Engine"), imp("Core", "Class", -3, "Texture2D"),
               imp("Core", "Package", 0, "GFxUI"), imp("Core", "Class", -5, "SwfMovie")]
    objects = []                                  # export 1 = the package, then every movie's pages, then the movies
    for obj, swf, pages in movies:
        for tex in pages:
            objects.append(("tex", tex[0], tex))
    for obj, swf, pages in movies:
        objects.append(("movie", obj, (swf, [p[0] for p in pages])))
    index_of = {name: 2 + k for k, (_, name, _) in enumerate(objects)}
    entries = [_export_entry(n, -2, 0, package, FLAGS_PACKAGE, net_counts=(len(objects),),
                             guid=uuid.uuid5(NAMESPACE, package).bytes, pkg_flags=0x20000001)]
    for kind, name, _ in objects:
        entries.append(_export_entry(n, -4 if kind == "tex" else -6, 1, name, FLAGS_OBJECT))

    n_exp = len(entries)
    head = bytearray(struct.pack("<IhhI", 0x9E2A83C1, 832, 46, 0)) + _fstring("None")
    summary_pos = len(head)
    head += bytes(32)
    ieguids_pos = len(head)
    head += struct.pack("<iiii", 0, 0, 0, 0) + uuid.uuid5(NAMESPACE, file).bytes
    gen_pos = len(head)
    head += struct.pack("<i", 1) + struct.pack("<iii", n_exp, 0, 0)
    head += struct.pack("<iiIi", ENGINE_VERSION, COOKER_VERSION, 0, 0) + struct.pack("<I", 0) + struct.pack("<ii", 0, 0)
    depends_off = len(head)
    head += bytes(4 * n_exp)
    header_size = len(head)

    datas = [struct.pack("<i", -1) + n("None")]
    at = header_size + len(datas[0])
    for net, (kind, name, payload) in enumerate(objects):
        if kind == "tex":
            _, w, h, rgba = payload
            d = _texture_data(n, net, name, w, h, rgba, at)
        else:
            swf, page_names = payload
            d = _movie_data(n, net, swf, [index_of[p] for p in page_names])
        datas.append(d)
        at += len(d)

    out = bytearray(head)
    offsets = []
    for d in datas:
        offsets.append(len(out))
        out += d
    name_off = len(out)
    for s in n.items:
        out += _fstring(s) + NAME_FLAGS
    import_off = len(out)
    out += b"".join(imports)
    export_off = len(out)
    for e, d, off in zip(entries, datas, offsets):
        e = bytearray(e)
        struct.pack_into("<ii", e, 32, len(d), off)
        out += e
    struct.pack_into("<I", out, 8, header_size)
    struct.pack_into("<IiiiIiII", out, summary_pos, PKG_FLAGS, len(n.items), name_off, n_exp, export_off,
                     len(imports), import_off, depends_off)
    struct.pack_into("<i", out, ieguids_pos, header_size)
    struct.pack_into("<iii", out, gen_pos + 4, n_exp, len(n.items), 0)
    return bytes(out)


def verify(d: bytes, movies, package: str) -> list:
    """Re-read the package: every export where its table says, every texture's payload offset pointing at its own
    bytes, every movie's RawData the converted movie."""
    (_flags, n_names, name_off, n_exp, export_off) = struct.unpack_from("<IiiiI", d, 21)
    names, p = [], name_off
    for _ in range(n_names):
        (ln,) = struct.unpack_from("<i", d, p)
        names.append(d[p + 4:p + 3 + ln].decode("latin-1"))
        p += 4 + ln + 8
    exports, p = {}, export_off
    for _ in range(n_exp):
        name = names[struct.unpack_from("<i", d, p + 12)[0]]
        size, off = struct.unpack_from("<ii", d, p + 32)
        (nnet,) = struct.unpack_from("<i", d, p + 44)
        exports[name] = (off, size)
        p += 48 + 4 * nnet + 20
    lines = []
    for obj, swf, pages in movies:
        for tname, w, h, _ in pages:
            off0, size = exports[tname]
            k = d.find(TEX_PRE, off0, off0 + size)
            ok = k >= 0
            (count,) = struct.unpack_from("<i", d, k + 16) if ok else (0,)
            q, lw, lh = k + 20, w, h
            for _ in range(count if ok else 0):             # each mip: header, its payload where it says, its size
                _fl, _el, sod, off = struct.unpack_from("<IiiI", d, q)
                if off != q + 16 or sod != lw * lh * 4 or struct.unpack_from("<ii", d, off + sod) != (lw, lh):
                    ok = False
                    break
                q, lw, lh = off + sod + 8, max(1, lw // 2), max(1, lh // 2)
            ok = ok and count > 0 and off0 + size - q == 36 and d[q:q + 16] == TEX_TAIL
            if not ok:
                raise ValueError(f"verify: texture {tname} is not laid out as written")
            lines.append(f"{package}.{tname}: {w}x{h}, {count} mips")
        off0, size = exports[obj]
        if d.find(swf, off0, off0 + size) < 0:
            raise ValueError(f"verify: {obj}'s RawData is not the converted movie")
        lines.append(f"{package}.{obj}: RawData {len(swf)} B")
    return lines
