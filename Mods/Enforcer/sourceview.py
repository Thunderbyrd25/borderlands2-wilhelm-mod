"""
The player's source files read through their own tables, for a source whose bytes are not where (or not how) the
release's manifest says (0.9.2; a Linux player, 2026-10-13: every segment of every TPS package failed its check on the
native Linux Pre-Sequel, "bytes at 205 are not the expected data").

The manifest addresses a source in its *virtual* space (a package decompressed, upkinflate's layout) and checks each
segment by the sha1 of its bytes on disk, which is exact but also fails for a file that holds the same content
compressed another way (another compressor or level, zlib instead of LZO, other chunk boundaries or file offsets) or
laid out a few bytes apart (a longer header). So when that check fails, assets.Sources asks this module for the same
virtual bytes from the player's file as the player's file describes itself, and accepts them when they hash to the
manifest's decompressed sha1 ("vsha1", delta_make.py):

* a package: its own summary (CompressionFlags: 1 zlib, 2 LZO), its own chunk table, or its whole-file wrapper, or no
  compression at all; a body segment is also looked for at the offset shifted by the difference of the two name-table
  offsets (a header of another length moves everything behind it);
* a texture cache: the compressed chunk at the same file offset, inflated with either codec;
* an audio pack: the entry of the same id, wherever the player's pack keeps it.

A package's summary is compared after normalisation (the chunk table taken out); a summary that differs anyway (its
GUID, its engine or cooker version) is used as the player has it, and the built file's own sha1 decides, since a target
copies only some of its fields. Every built file is checked against the manifest's sha1 whatever this module returns.
"""
import os
import struct
import zlib

try:
    from . import upkinflate
except ImportError:                                   # dev tools and tests import this as a plain module
    import upkinflate

TAG = upkinflate.TAG
CODECS = {1: "zlib", 2: "lzo"}


def inflate_block(raw: bytes, out_len: int, codec: str) -> bytes:
    """One compressed block; codec "lzo", "zlib" or "any" (LZO first, then zlib)."""
    if codec == "zlib":
        return zlib.decompress(raw)
    if codec == "lzo":
        return upkinflate.lzo_decompress(raw, out_len)
    try:
        data = upkinflate.lzo_decompress(raw, out_len)
        if len(data) == out_len:
            return data
    except Exception:  # noqa: BLE001  not LZO: try zlib
        pass
    return zlib.decompress(raw)


def inflate_chunk(c: bytes, at: int = 0, codec: str = "any"):
    """One FCompressedChunk at `at` with either codec: (payload, bytes consumed)."""
    tag, bsz, csz, usz = struct.unpack_from("<IIII", c, at)
    if tag != TAG or bsz <= 0:
        raise ValueError(f"no chunk at {at}")
    nblk = (usz + bsz - 1) // bsz
    q = at + 16 + 8 * nblk
    out = bytearray()
    for k in range(nblk):
        bcs, bus = struct.unpack_from("<II", c, at + 16 + 8 * k)
        out += inflate_block(c[q:q + bcs], bus, codec)
        q += bcs
    if len(out) != usz:
        raise ValueError(f"chunk at {at} inflated to {len(out)} B, expected {usz}")
    return bytes(out), q - at


def header_fields(t: bytes) -> dict:
    """The summary fields that say which build a package is from."""
    ver, lic = struct.unpack_from("<HH", t, 4)
    p0 = upkinflate.fstring_len(t, 12)
    flags, names, name_off = struct.unpack_from("<Iii", t, p0)
    guid = t[p0 + 48:p0 + 64].hex()
    cpos = upkinflate._summary_positions(t)
    engine, cooker = struct.unpack_from("<ii", t, cpos - 8)
    cflags, nchunks = struct.unpack_from("<Ii", t, cpos)
    return {"version": f"{ver}/{lic}", "engine": engine, "cooker": cooker, "compression": cflags, "chunks": nchunks,
            "flags": f"{flags:#x}", "names": names, "name_offset": name_off, "guid": guid}


def describe(fields: dict | None, ours: dict | None = None) -> str:
    """'package version 864/... engine ...' with the release's values beside the ones that differ."""
    if not fields:
        return "not readable as a package"
    out = []
    for k in ("version", "engine", "cooker", "compression", "chunks", "names", "guid"):
        v = fields.get(k)
        if ours and k in ours and ours[k] != v:
            out.append(f"{k} {v} (release: {ours[k]})")
        elif k in ("version", "engine", "compression"):
            out.append(f"{k} {v}")
    return ", ".join(out)


class PackageView:
    """A package as its own tables describe it, read in its virtual (decompressed) space."""

    def __init__(self, path: str):
        self.path = path
        self.fh = open(path, "rb")
        self.size = os.path.getsize(path)
        head = self._raw(0, min(self.size, 1 << 16))
        if len(head) < 64 or struct.unpack_from("<I", head, 0)[0] != TAG:
            raise ValueError("not a package")
        bsz, csz, usz = struct.unpack_from("<III", head, 4)
        nblk = (usz + bsz - 1) // bsz if 0 < bsz <= 1 << 24 else 0
        self.blocks, self.chunks, self.fields = [], [], None
        if nblk and csz == self.size - 16 - 8 * nblk:          # a whole-file wrapper around an ordinary package
            self.mode, self.codec = "whole", "any"
            q, voff = 16 + 8 * nblk, 0
            table = self._raw(16, 8 * nblk)
            for k in range(nblk):
                bcs, bus = struct.unpack_from("<II", table, 8 * k)
                self.blocks.append((voff, bus, q, bcs))
                voff += bus
                q += bcs
            inner = self.read(0, min(voff, 1 << 16))
            try:
                self.fields = header_fields(inner)
            except struct.error:
                self.fields = None
            self.name_offset = self.fields["name_offset"] if self.fields else None
            return
        t = head
        cflags_pos = upkinflate._summary_positions(t)
        cflags, nchunks = struct.unpack_from("<Ii", t, cflags_pos)
        end = cflags_pos + 8 + 16 * max(0, nchunks)
        if end > len(t):
            t = self._raw(0, end)
        self.fields = header_fields(t)
        self.name_offset = self.fields["name_offset"]
        if cflags and nchunks > 0:
            self.mode = "chunks"
            self.codec = CODECS.get(cflags & 3, "any")
            self.chunks = sorted(struct.unpack_from("<iiii", t, cflags_pos + 8 + 16 * k) for k in range(nchunks))
            header_end = min(uo for uo, us, co, cs in self.chunks)
            first_co = min(co for uo, us, co, cs in self.chunks)
            t = self._raw(0, first_co) if first_co > len(t) else t[:first_co]
            self.summary = upkinflate.decompressed_summary(t, cflags_pos, nchunks, header_end)
        else:
            self.mode, self.codec = "raw", None
            self.summary = None

    def close(self) -> None:
        try:
            self.fh.close()
        except OSError:
            pass

    def _raw(self, off: int, n: int) -> bytes:
        self.fh.seek(off)
        return self.fh.read(n)

    def _payload(self, k: int, cache: dict | None) -> bytes:
        key = (self.path, k)
        if cache is not None and key in cache:
            return cache[key]
        if self.mode == "whole":
            voff, vlen, foff, flen = self.blocks[k]
            data = inflate_block(self._raw(foff, flen), vlen, self.codec)
        else:
            uo, us, co, cs = self.chunks[k]
            data, _ = inflate_chunk(self._raw(co, cs), 0, self.codec)
            if len(data) != us:
                raise ValueError(f"chunk at {co} inflated to {len(data)} B, expected {us}")
        if cache is not None:
            cache[key] = data
        return data

    def read(self, off: int, n: int, cache: dict | None = None) -> bytes:
        """Bytes [off, off + n) of the decompressed package (zero-filled where no chunk reaches, as upkinflate)."""
        if self.mode == "raw":
            return self._raw(off, n)
        out = bytearray(n)
        end = off + n
        if self.mode == "chunks":
            hs = len(self.summary)
            if off < hs:
                take = self.summary[off:min(end, hs)]
                out[0:len(take)] = take
            spans = [(uo, us) for uo, us, co, cs in self.chunks]
        else:
            spans = [(voff, vlen) for voff, vlen, foff, flen in self.blocks]
        for k, (a, ln) in enumerate(spans):
            if a >= end or a + ln <= off:
                continue
            data = self._payload(k, cache)
            lo, hi = max(off, a), min(end, a + ln)
            out[lo - off:hi - off] = data[lo - a:hi - a]
        return bytes(out)

    def virtual_summary(self, n: int) -> bytes:
        """The summary as upkinflate normalises it (chunk table out, PKG_StoreCompressed off)."""
        if self.mode == "chunks":
            return self.summary
        return self.read(0, n)


class PckView:
    """A Wwise file package's entries by id."""

    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as fh:
            head = fh.read(28)
            magic, hdr, ver, langsz, bnksz, sndsz, extsz = struct.unpack_from("<4sIIIIII", head, 0)
            if magic != b"AKPK":
                raise ValueError("not a Wwise file package")
            fh.seek(28 + langsz)
            tables = fh.read(bnksz + sndsz)
        self.entries = {}
        for base in (0, bnksz):
            n = struct.unpack_from("<I", tables, base)[0]
            for k in range(n):
                fid, blk, fsize, start, lang = struct.unpack_from("<IIIII", tables, base + 4 + 20 * k)
                self.entries.setdefault(fid, (start * blk, fsize))

    def read(self, fid: int) -> bytes | None:
        e = self.entries.get(fid)
        if e is None:
            return None
        with open(self.path, "rb") as fh:
            fh.seek(e[0])
            return fh.read(e[1])


def tfc_chunk(path: str, foff: int, flen: int) -> bytes | None:
    """The texture-cache chunk at foff, inflated with whichever codec it was made with (None: no chunk there)."""
    with open(path, "rb") as fh:
        fh.seek(foff)
        head = fh.read(16)
        if len(head) < 16 or struct.unpack_from("<I", head, 0)[0] != TAG:
            return None
        bsz, csz, usz = struct.unpack_from("<III", head, 4)
        if bsz <= 0:
            return None
        nblk = (usz + bsz - 1) // bsz
        fh.seek(foff)
        raw = fh.read(16 + 8 * nblk + csz)
    try:
        return inflate_chunk(raw, 0, "any")[0]
    except Exception:  # noqa: BLE001
        return None
