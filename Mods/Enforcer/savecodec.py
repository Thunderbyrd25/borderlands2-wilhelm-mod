"""
Borderlands 2's save and profile file formats, read and written in plain Python (the game's interpreter has no C
modules, so LZO comes from upkinflate.lzo1x_decompress; writing uses a literal-only LZO1X stream, which every LZO1X
decompressor accepts). No unrealsdk: savepark.py's offline tests and its game-closed CLI import this too.

  wrapper       SHA-1 of the rest, the unpacked size (big-endian u32), then LZO1X data. profile.bin and SaveXXXX.sav.
  profile.bin   int32 count, then per setting: owner byte, int32 id, type byte, value, advertisement byte, all
                big-endian (types: 1 int32, 2 int64, 3 double, 4 string, 5 float, 6 blob, 7 date, 8 byte).
                Setting 116 (WPS_LastSavedId) names the save the main menu loads at startup.
  SaveXXXX.sav  int32 size (big-endian), 'WSG', version 2, CRC32 of the protobuf, its size (little-endian on PC),
                then the protobuf Huffman-coded (the tree first: 1 + 8 bits = leaf, 0 = node, left then right; bits MSB
                first). Fields used: 1 class, 2 level, 19 -> 1 character name, 20 SaveGameId (the number the game
                writes the file back under: GetSaveGameNameFromid), 45 the class's DLC package id (absent on the base
                classes; Gaige 2, Krieg 6, the Jack mod 26, Zane 27, Wilhelm 28, Nisha 31).
"""
import hashlib
import heapq
import struct
import zlib

try:
    from .upkinflate import lzo1x_decompress
except ImportError:                                   # offline tests / the CLI import this as a plain module
    from upkinflate import lzo1x_decompress

LAST_SAVED_ID = 116
FIELD_CLASS, FIELD_LEVEL, FIELD_UI, FIELD_SAVE_ID, FIELD_DLC_PACKAGE = 1, 2, 19, 20, 45


# ---------------------------------------------------------------- the wrapper
def lzo1x_literal_stream(data: bytes) -> bytes:
    """A valid LZO1X stream that stores `data` as one literal run (what lzo1x_1_compress itself emits for incompressible
    input), then the end marker. Bigger than a real compressor's output, never wrong."""
    n = len(data)
    out = bytearray()
    if n == 0:
        return bytes([0x11, 0, 0])
    if n <= 238:
        out.append(17 + n)
    else:                                                 # 0, then (n - 18) as 255s-in-zeros + remainder
        out.append(0)
        tt = n - 18
        while tt > 255:
            tt -= 255
            out.append(0)
        out.append(tt)
    out += data
    out += bytes([0x11, 0, 0])
    return bytes(out)


def unwrap(raw: bytes) -> bytes:
    if len(raw) < 24 or hashlib.sha1(raw[20:]).digest() != raw[:20]:
        raise ValueError("SHA-1 does not match")
    (size,) = struct.unpack(">I", raw[20:24])
    out = lzo1x_decompress(raw[24:], size)
    if len(out) != size:
        raise ValueError("LZO size does not match")
    return out


def wrap(data: bytes) -> bytes:
    body = struct.pack(">I", len(data)) + lzo1x_literal_stream(data)
    return hashlib.sha1(body).digest() + body


# ---------------------------------------------------------------- protobuf
def _varint(b: bytes, p: int):
    v = s = 0
    while True:
        x = b[p]
        p += 1
        v |= (x & 0x7F) << s
        s += 7
        if not x & 0x80:
            return v, p


def _enc_varint(v: int) -> bytes:
    if v < 0:
        v &= (1 << 64) - 1
    out = bytearray()
    while True:
        x = v & 0x7F
        v >>= 7
        if v:
            out.append(x | 0x80)
        else:
            out.append(x)
            return bytes(out)


def fields(b: bytes):
    """(field, wire type, value, start, end) per top-level entry."""
    p = 0
    while p < len(b):
        start = p
        key, p = _varint(b, p)
        f, wt = key >> 3, key & 7
        if wt == 0:
            v, p = _varint(b, p)
        elif wt == 2:
            n, p = _varint(b, p)
            v, p = b[p:p + n], p + n
        elif wt == 5:
            v, p = b[p:p + 4], p + 4
        elif wt == 1:
            v, p = b[p:p + 8], p + 8
        else:
            raise ValueError(f"protobuf wire type {wt}")
        if p > len(b):
            raise ValueError("protobuf runs past its end")
        yield f, wt, v, start, p


# ---------------------------------------------------------------- Huffman
_PEEK = 10


def _huffman_decode(data: bytes, out_size: int) -> bytes:
    """Table-driven (the bits as a '0'/'1' string, a _PEEK-bit lookup for the short codes, longer ones by length):
    a 60 KB save reads in a fraction of the per-bit walk's 0.4 s."""
    nbits = len(data) * 8
    s = format(int.from_bytes(data, "big"), f"0{nbits}b") if data else ""
    pos = 0
    codes = {}

    def node(prefix, depth=0):
        nonlocal pos
        if depth > 64:
            raise ValueError("Huffman tree too deep")
        if pos >= nbits:
            raise ValueError("Huffman tree ends early")
        if s[pos] == "1":
            if pos + 9 > nbits:
                raise ValueError("Huffman tree ends early")
            codes[prefix] = int(s[pos + 1:pos + 9], 2)
            pos += 9
            return
        pos += 1
        node(prefix + "0", depth + 1)
        node(prefix + "1", depth + 1)
    node("")
    if "" in codes:                                  # a lone leaf: every byte is that one, no bits per byte
        return bytes([codes[""]]) * out_size
    s += "0" * (64 + _PEEK)                          # slices near the end stay full length (checked below)
    short = {}
    longer = {}
    for code, sym in codes.items():
        n = len(code)
        if n <= _PEEK:
            pad = _PEEK - n
            for ext in range(1 << pad):
                short[code + (format(ext, f"0{pad}b") if pad else "")] = (sym, n)
        else:
            longer[code] = sym
    lengths = sorted({len(c) for c in longer})
    out = bytearray(out_size)
    i = 0
    while i < out_size:
        hit = short.get(s[pos:pos + _PEEK])
        if hit is not None:
            out[i] = hit[0]
            pos += hit[1]
        else:
            for n in lengths:
                sym = longer.get(s[pos:pos + n])
                if sym is not None:
                    out[i] = sym
                    pos += n
                    break
            else:
                raise ValueError("Huffman code not in the tree")
        i += 1
    if pos > nbits:
        raise ValueError("Huffman data ends early")
    return bytes(out)


def _huffman_encode(data: bytes) -> bytes:
    """The tree (pre-order: 0 = node, 1 + 8 bits = leaf) then each byte's code, MSB first, zero-padded. Two symbols at
    least (a lone symbol gets a dummy sibling), so every code has at least one bit."""
    freq = [0] * 256
    for x in data:
        freq[x] += 1
    heap = [(c, i, i) for i, c in enumerate(freq) if c]
    if len(heap) == 1:
        sym = heap[0][2]
        heap.append((0, 256, (sym + 1) & 0xFF))
    heapq.heapify(heap)
    order = 1000
    while len(heap) > 1:
        c1, _, a = heapq.heappop(heap)
        c2, _, b = heapq.heappop(heap)
        order += 1
        heapq.heappush(heap, (c1 + c2, order, (a, b)))
    tree = heap[0][2]
    codes = {}
    bits = []

    def walk(n, prefix):
        if isinstance(n, tuple):
            bits.append(0)
            walk(n[0], prefix + "0")
            walk(n[1], prefix + "1")
        else:
            bits.append(1)
            bits.extend((n >> (7 - i)) & 1 for i in range(8))
            codes[n] = prefix
    walk(tree, "")
    out = bytearray()
    acc = 0
    nacc = 0
    for b in bits:
        acc = (acc << 1) | b
        nacc += 1
        if nacc == 8:
            out.append(acc)
            acc = nacc = 0
    table = {k: (int(v, 2), len(v)) for k, v in codes.items()}
    for x in data:
        code, length = table[x]
        acc = (acc << length) | code
        nacc += length
        while nacc >= 8:
            nacc -= 8
            out.append((acc >> nacc) & 0xFF)
        acc &= (1 << nacc) - 1
    if nacc:
        out.append((acc << (8 - nacc)) & 0xFF)
    return bytes(out)


# ---------------------------------------------------------------- saves
def read_save(raw: bytes) -> tuple:
    """(protobuf, header) of a save file's bytes; header = (endian, version) for write_save."""
    inner = unwrap(raw)
    if inner[4:7] != b"WSG":
        raise ValueError("not a WSG save")
    endian = "<"
    ver, crc, size = struct.unpack("<IIi", inner[7:19])
    if ver != 2:
        endian = ">"
        ver, crc, size = struct.unpack(">IIi", inner[7:19])
    if ver != 2 or size < 0:
        raise ValueError(f"unknown save version {ver}")
    pb = _huffman_decode(inner[19:], size)
    if zlib.crc32(pb) & 0xFFFFFFFF != crc:
        raise ValueError("save CRC does not match")
    return pb, (endian, ver)


def save_class(raw: bytes) -> str:
    """Field 1 (the class definition's path) from the protobuf's first bytes only: the cheap first look of a scan."""
    inner = unwrap(raw)
    if inner[4:7] != b"WSG":
        raise ValueError("not a WSG save")
    ver, _crc, size = struct.unpack("<IIi", inner[7:19])
    if ver != 2:
        _v, _crc, size = struct.unpack(">IIi", inner[7:19])
    n = min(size, 160)
    head = _huffman_decode(inner[19:19 + 300 + n * 8], n)    # the tree (<= 288 bytes) and n codes of <= 64 bits
    for f, wt, v, _s, _e in fields_prefix(head):
        if f == FIELD_CLASS and wt == 2:
            return v.decode("utf-8", "replace")
    return ""


def fields_prefix(b: bytes):
    """fields() over a truncated protobuf: stops at the first entry that runs past the end."""
    try:
        for entry in fields(b):
            yield entry
    except (ValueError, IndexError):
        return


def write_save(pb: bytes, header=("<", 2)) -> bytes:
    endian, ver = header
    body = b"WSG" + struct.pack(endian + "IIi", ver, zlib.crc32(pb) & 0xFFFFFFFF, len(pb)) + _huffman_encode(pb)
    return wrap(struct.pack(">i", len(body)) + body)


def save_info(raw: bytes) -> dict:
    """{'name', 'class', 'level', 'package_id' (None for the base classes), 'save_id' (field 20, or None)}."""
    pb, _ = read_save(raw)
    info = {"name": "?", "class": "?", "level": 0, "package_id": None, "save_id": None}
    for f, wt, v, _s, _e in fields(pb):
        if f == FIELD_CLASS and wt == 2:
            info["class"] = v.decode("utf-8", "replace").split(".")[-1]
        elif f == FIELD_LEVEL and wt == 0:
            info["level"] = v
        elif f == FIELD_DLC_PACKAGE and wt == 0:
            info["package_id"] = v
        elif f == FIELD_SAVE_ID and wt == 0:
            info["save_id"] = v
        elif f == FIELD_UI and wt == 2:
            for sf, sw, sv, _a, _b in fields(v):
                if sf == 1 and sw == 2:
                    info["name"] = sv.decode("utf-8", "replace")
    return info


def set_save_id(raw: bytes, new_id: int) -> bytes:
    """The save with its SaveGameId (field 20) changed; every other byte of the protobuf kept. Raises when the save has
    no field 20 or the result does not read back as the same save with the new id."""
    pb, header = read_save(raw)
    out = bytearray()
    found = 0
    for f, wt, v, s, e in fields(pb):
        if f == FIELD_SAVE_ID and wt == 0:
            out += _enc_varint((FIELD_SAVE_ID << 3) | 0) + _enc_varint(new_id)
            found += 1
        else:
            out += pb[s:e]
    if found != 1:
        raise ValueError(f"save has {found} SaveGameId fields")
    new_raw = write_save(bytes(out), header)
    pb2, _ = read_save(new_raw)
    if pb2 != bytes(out):
        raise ValueError("re-encoded save does not read back")
    old = [(f, v) for f, _w, v, _s, _e in fields(pb) if f != FIELD_SAVE_ID]
    new = [(f, v) for f, _w, v, _s, _e in fields(pb2) if f != FIELD_SAVE_ID]
    if old != new or save_info(new_raw)["save_id"] != new_id:
        raise ValueError("re-encoded save differs beyond its SaveGameId")
    return new_raw


# ---------------------------------------------------------------- profile.bin
_FIXED = {1: 4, 2: 8, 3: 8, 5: 4, 7: 8, 8: 1}


def profile_settings(data: bytes) -> dict:
    """{setting id: (type, offset of the value, value)}."""
    (count,) = struct.unpack_from(">i", data, 0)
    p, out = 4, {}
    for _ in range(count):
        (sid,) = struct.unpack_from(">i", data, p + 1)
        typ = data[p + 5]
        p += 6
        at = p
        if typ in _FIXED:
            p += _FIXED[typ]
        elif typ in (4, 6):
            (n,) = struct.unpack_from(">i", data, p)
            p += 4 + n
        else:
            raise ValueError(f"profile setting {sid}: unknown type {typ}")
        value = struct.unpack_from(">i", data, at)[0] if typ == 1 else data[at:p]
        out[sid] = (typ, at, value)
        p += 1
    if p != len(data):
        raise ValueError(f"profile.bin: {len(data) - p} bytes left after {count} settings")
    return out


def profile_last_saved_id(raw: bytes):
    s = profile_settings(unwrap(raw))
    if LAST_SAVED_ID in s and s[LAST_SAVED_ID][0] == 1:
        return s[LAST_SAVED_ID][2]
    return None


def profile_with_last_saved_id(raw: bytes, file_id: int) -> bytes:
    data = bytearray(unwrap(raw))
    settings = profile_settings(bytes(data))
    if LAST_SAVED_ID not in settings or settings[LAST_SAVED_ID][0] != 1:
        raise ValueError("profile.bin has no last-saved id")
    struct.pack_into(">i", data, settings[LAST_SAVED_ID][1], file_id)
    new = wrap(bytes(data))
    check = profile_settings(unwrap(new))
    if check[LAST_SAVED_ID][2] != file_id or len(check) != len(settings):
        raise ValueError("profile.bin re-read differs")
    return new
