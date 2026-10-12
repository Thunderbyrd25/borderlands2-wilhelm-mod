"""
Cooked-file decompression shared by the delta tools and the in-game builder: the same bytes on the
developer's machine (where the deltas are made) and on the player's (where they are applied).

* A package is inflated to the layout upk_decompress.py describes: every LZO chunk at its
  uncompressed offset, the summary with a cleared CompressionFlags/ChunkCount and no chunk table,
  PKG_StoreCompressed off. Whole-file compressed packages (a single FCompressedChunk around an
  ordinary package; BL2's Startup.upk) are unwrapped first.
* A source of kind "package+swf:<object path>" is the inflated package with the decompressed body of
  that SwfMovie (its RawData after the 8-byte SWF header, zlib-inflated for CFX/CWS) appended: TPS
  keeps its HUD movie compressed, so the Flash tags Sponsored By's slot movie is made of exist
  verbatim only in the inflated body (Doppelganger_HUD.upk, 2026-09-25).
* A texture file cache is a run of FCompressedChunks (one per streamed mip); it inflates to the
  chunks' payloads back to back, with an index of where each landed so a builder that needs only a
  few mips inflates only those.

LZO comes from the C module where there is one (the tools) and from lzo1x_decompress below, which
is plain Python, in the game (its interpreter has no extension modules).
"""
import struct
import zlib

try:
    from . import pace as _pace
except ImportError:                                   # dev tools import this as a plain module
    import pace as _pace


def lzo1x_decompress(src, out_len: int) -> bytes:
    """LZO1X decompression in plain Python (the game's interpreter has no C module): one state machine, the match copy
    inlined (a call per match was a quarter of the time), slices for every copy."""
    out = bytearray(out_len)
    src = bytes(src)
    ip = 0
    op = 0
    t = src[0]
    state = 0                                   # 0 = loop, 1 = first_literal_run, 2 = match, 3 = match_next
    steps = 0
    if t > 17:
        ip = 1
        t -= 17
        out[0:t] = src[1:1 + t]
        op = t
        ip += t
        if t < 4:
            t = src[ip]
            ip += 1
            state = 2
        else:
            state = 1
    while True:
        steps += 1
        if not steps & 255 and _pace._on:       # a paced build gives the game thread its frame back (pace.py)
            _pace.checkpoint()
        if state == 2:
            if t >= 64:
                m_pos = op - 1 - ((t >> 2) & 7) - (src[ip] << 3)
                ip += 1
                length = (t >> 5) + 1
            elif t >= 32:
                t &= 31
                if t == 0:
                    while src[ip] == 0:
                        t += 255
                        ip += 1
                    t += 31 + src[ip]
                    ip += 1
                m_pos = op - 1 - ((src[ip] | (src[ip + 1] << 8)) >> 2)
                ip += 2
                length = t + 2
            elif t >= 16:
                m_pos = op - ((t & 8) << 11)
                t &= 7
                if t == 0:
                    while src[ip] == 0:
                        t += 255
                        ip += 1
                    t += 7 + src[ip]
                    ip += 1
                m_pos -= (src[ip] | (src[ip + 1] << 8)) >> 2
                ip += 2
                if m_pos == op:
                    break                       # end marker
                m_pos -= 0x4000
                length = t + 2
            else:
                m_pos = op - 1 - (t >> 2) - (src[ip] << 2)
                ip += 1
                length = 2
            # copy the match
            if m_pos < 0:
                raise ValueError("lookbehind underrun")
            end = m_pos + length
            if end <= op:
                out[op:op + length] = out[m_pos:end]
            else:
                span = op - m_pos
                if span == 1:
                    out[op:op + length] = out[m_pos:op] * length
                else:
                    reps, rem = divmod(length, span)
                    chunk = out[m_pos:op]
                    out[op:op + length] = chunk * reps + chunk[:rem]
            op += length
            t = src[ip - 2] & 3
            if t == 0:
                state = 0
                continue
            # match_next: t literals, then the next instruction
            out[op:op + t] = src[ip:ip + t]
            op += t
            ip += t
            t = src[ip]
            ip += 1
            continue
        if state == 0:
            t = src[ip]
            ip += 1
            if t >= 16:
                state = 2
                continue
            if t == 0:
                while src[ip] == 0:
                    t += 255
                    ip += 1
                t += 15 + src[ip]
                ip += 1
            t += 3
            out[op:op + t] = src[ip:ip + t]
            op += t
            ip += t
            state = 1
            continue
        # state 1: first_literal_run
        t = src[ip]
        ip += 1
        if t >= 16:
            state = 2
            continue
        m_pos = op - (1 + 0x0800) - (t >> 2) - (src[ip] << 2)
        ip += 1
        if m_pos < 0:
            raise ValueError("lookbehind underrun")
        if m_pos + 3 <= op:
            out[op:op + 3] = out[m_pos:m_pos + 3]
        else:
            span = op - m_pos
            chunk = out[m_pos:op]
            out[op:op + 3] = (chunk * 3)[:3]
        op += 3
        t = src[ip - 2] & 3
        if t == 0:
            state = 0
            continue
        out[op:op + t] = src[ip:ip + t]
        op += t
        ip += t
        t = src[ip]
        ip += 1
        state = 2
    if op != out_len:
        raise ValueError(f"decompressed {op} bytes, expected {out_len}")
    return bytes(out)


try:
    import lzo as _lzo

    def lzo_decompress(data: bytes, out_len: int) -> bytes:
        return _lzo.decompress(bytes(data), False, out_len)
except ImportError:                                           # pragma: no cover - the game's interpreter
    def lzo_decompress(data: bytes, out_len: int) -> bytes:
        return lzo1x_decompress(bytes(data), out_len)

TAG = 0x9E2A83C1
PKG_STORE_COMPRESSED = 0x02000000


def fstring_len(t, p):
    n = struct.unpack_from("<i", t, p)[0]
    return p + 4 + (-2 * n if n < 0 else n)


def inflate_chunk(c: bytes, at: int = 0):
    """One FCompressedChunk at `at`: (payload, bytes consumed)."""
    tag, bsz, csz, usz = struct.unpack_from("<IIII", c, at)
    if tag != TAG:
        raise ValueError(f"no chunk at {at}")
    nblk = (usz + bsz - 1) // bsz
    q = at + 16 + 8 * nblk
    out = bytearray()
    for k in range(nblk):
        bcs, bus = struct.unpack_from("<II", c, at + 16 + 8 * k)
        out += lzo_decompress(c[q:q + bcs], bus)
        q += bcs
    if len(out) != usz:
        raise ValueError(f"chunk at {at} inflated to {len(out)} B, expected {usz}")
    return bytes(out), q - at


def _summary_positions(t: bytes):
    p = fstring_len(t, 12)
    p += 48 + 16
    gens, = struct.unpack_from("<i", t, p)
    p += 4 + 12 * gens
    p += 8
    return p                                                  # CompressionFlags


def package_chunks(t: bytes):
    """(cflags_pos, [(uncompressed offset, uncompressed size, compressed offset, compressed size)])."""
    cflags_pos = _summary_positions(t)
    cflags, nchunks = struct.unpack_from("<Ii", t, cflags_pos)
    if cflags == 0 or nchunks == 0:
        return cflags_pos, []
    return cflags_pos, [struct.unpack_from("<iiii", t, cflags_pos + 8 + 16 * k) for k in range(nchunks)]


def decompressed_summary(t: bytes, cflags_pos: int, nchunks: int, name_off: int) -> bytes:
    table_end = cflags_pos + 8 + 16 * nchunks
    first_co = min(struct.unpack_from("<iiii", t, cflags_pos + 8 + 16 * k)[2] for k in range(nchunks))
    tail = t[table_end:first_co]
    out = bytearray(t[:cflags_pos]) + struct.pack("<Ii", 0, 0) + tail
    if len(out) != name_off:
        raise ValueError(f"summary is {len(out)} B but the name table starts at {name_off}")
    p0 = fstring_len(t, 12)
    flags = struct.unpack_from("<I", out, p0)[0]
    struct.pack_into("<I", out, p0, flags & ~PKG_STORE_COMPRESSED)
    return bytes(out)


def unwrap_whole_file(t: bytes) -> bytes:
    """A whole-file compressed package -> the package inside; anything else unchanged."""
    if struct.unpack_from("<I", t, 0)[0] != TAG:
        raise ValueError("not a package")
    bsz, csz, usz = struct.unpack_from("<III", t, 4)
    if bsz == 0x20000 and csz == len(t) - 16 - 8 * ((usz + bsz - 1) // bsz):
        payload, _ = inflate_chunk(t, 0)
        return payload
    return t


def inflate_package(t: bytes, only=None) -> bytes:
    """The decompressed package. With `only` (an iterable of (offset, length) ranges of the
    decompressed file) just the chunks those ranges touch are inflated; the rest stays zero."""
    t = unwrap_whole_file(t)
    cflags_pos, chunks = package_chunks(t)
    if not chunks:
        return t
    total = max(uo + us for uo, us, co, cs in chunks)
    out = bytearray(total)
    header_end = min(uo for uo, us, co, cs in chunks)
    out[:header_end] = decompressed_summary(t, cflags_pos, len(chunks), header_end)
    wanted = None
    if only is not None:
        wanted = list(only)
    for uo, us, co, cs in chunks:
        if wanted is not None and not any(a < uo + us and a + n > uo for a, n in wanted):
            continue
        payload, _ = inflate_chunk(t, co)
        if len(payload) != us:
            raise ValueError(f"chunk at {uo} inflated to {len(payload)} B, expected {us}")
        out[uo:uo + us] = payload
    return bytes(out)


def _read_name(t: bytes, p: int):
    n = struct.unpack_from("<i", t, p)[0]
    if n < 0:
        return t[p + 4:p + 4 - 2 * n].decode("utf-16-le")[:-1], p + 4 - 2 * n
    return t[p + 4:p + 4 + n].decode("latin-1")[:-1], p + 4 + n


def swf_body(pkg: bytes, obj_path: str) -> bytes:
    """The SWF body (tags after the 8-byte header, inflated) of the SwfMovie at `obj_path` in an
    inflated package: names and exports read from the summary, the object found by its outer chain
    of exports, its RawData taken from the tagged block."""
    p = fstring_len(pkg, 12)
    name_count, name_off, export_count, export_off = struct.unpack_from("<iiii", pkg, p + 4)
    names = []
    q = name_off
    for _ in range(name_count):
        s, q = _read_name(pkg, q)
        names.append(s)
        q += 8
    exports = []
    q = export_off
    for _ in range(export_count):
        outer, = struct.unpack_from("<i", pkg, q + 8)
        ni, nn = struct.unpack_from("<ii", pkg, q + 12)
        size, off = struct.unpack_from("<ii", pkg, q + 32)
        net, = struct.unpack_from("<i", pkg, q + 44)
        exports.append((outer, names[ni] + (f"_{nn - 1}" if nn else ""), size, off))
        q += 48 + 4 * net + 20

    def path(i):
        parts = []
        while i > 0:
            outer, name, _s, _o = exports[i - 1]
            parts.append(name)
            i = outer
        return ".".join(reversed(parts))
    idx = next((i for i in range(1, export_count + 1) if path(i) == obj_path), None)
    if idx is None:
        raise ValueError(f"{obj_path} is not in the package")
    _outer, _name, size, off = exports[idx - 1]
    data = pkg[off:off + size]
    k = data.find(struct.pack("<ii", names.index("RawData"), 0))
    if k < 0:
        raise ValueError(f"{obj_path} has no RawData")
    cnt, = struct.unpack_from("<i", data, k + 24)
    raw = data[k + 28:k + 28 + cnt]
    return zlib.decompress(raw[8:]) if raw[:3] in (b"CFX", b"CWS") else raw[8:]


def inflate_source(t: bytes, kind: str) -> bytes:
    """A package source as the delta tools and the builder both see it (kind "package" or
    "package+swf:<object path>")."""
    data = inflate_package(t)
    if kind.startswith("package+swf:"):
        data += swf_body(data, kind.split(":", 1)[1])
    return data


def tfc_index(t: bytes):
    """[(inflated offset, file offset, inflated size, file size)] for every chunk of a texture cache."""
    index = []
    p = 0
    off = 0
    n = len(t)
    while p + 16 <= n:
        if struct.unpack_from("<I", t, p)[0] != TAG:
            q = t.find(struct.pack("<I", TAG), p + 1)     # a raw mip between chunks: skipped (nothing of ours came from one)
            if q < 0:
                break
            p = q
            continue
        tag, bsz, csz, usz = struct.unpack_from("<IIII", t, p)
        nblk = (usz + bsz - 1) // bsz
        size = 16 + 8 * nblk + csz
        index.append((off, p, usz, size))
        off += usz
        p += size
    return index


def inflate_tfc(t: bytes, only=None, index=None) -> bytes:
    """The cache's chunk payloads back to back (zero where `only` does not reach)."""
    index = index or tfc_index(t)
    total = sum(e[2] for e in index)
    out = bytearray(total)
    wanted = list(only) if only is not None else None
    for off, p, usz, size in index:
        if wanted is not None and not any(a < off + usz and a + n > off for a, n in wanted):
            continue
        payload, _ = inflate_chunk(t, p)
        out[off:off + usz] = payload
    return bytes(out)
