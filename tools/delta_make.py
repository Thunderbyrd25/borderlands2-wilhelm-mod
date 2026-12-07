"""
Describe every game file the Enforcer installs as copies out of the player's own Pre-Sequel / Borderlands 2 files plus
our own bytes, so the release carries no TPS content (the Jack mod's delta_make.py, 2026-09-17; memory: "No-
redistribution delta build: ship deltas, assets.py rebuilds; rerun delta_make after any package change").

    python tools/delta_make.py [--version <v>] [--only <substring>]

Input: the dev-built files (tools/install.py outputs(): work/package, work/ui, work/customs/out, work/audio/Compat) and
the TPS / BL2 sources below. Output: Mods/Enforcer/assets/ -- one .delta per target, assets_manifest.json, the files
that are ours outright, and for GD_Wilhelm_UI.upk its recipe (ui_recipe.json, see below).

Delta: MAGIC + zlib(op stream), ops b'L' u32 len bytes (ours) | b'C' u16 source u64 offset u32 len (a copy). Offsets are
in the source's *virtual* space: a package as upkinflate inflates it (+ an SwfMovie body behind it for kind
"package+swf:<path>"), a texture cache / audio pack as just the chunks / entries some target uses, back to back. Each
source lists only the segments a target reads ([voff, vlen, file offset, file length, sha1 of the file bytes, codec,
extra]), so the player's builder reads, verifies and inflates just those (no whole 1.5 GB cache, no 79 MB Startup in a
32-bit game) and a source that differs from ours somewhere else still works. Every built file is checked against
the target's sha1 anyway.

Matching (the Jack mod's): every source is indexed by the hash of each 64-byte block at a 64-byte stride; the target
is probed at every byte offset and a hit is extended both ways. MIN_COPY is 128 (not Jack's 1024): any run of TPS bytes
long enough to contain an aligned block is a copy, so build_release.py can check that no literal carries TPS content.

GD_Wilhelm_UI.upk is not a byte delta: its textures are TPS images decoded, cropped, resized and re-hued, bytes no TPS
file has. tools/wilhelm_ui.py records what it did (work/ui/ui_recipe.json); here the inputs that recipe reads (TPS's
DXT mips, the uncompressed HUD movie) become one "input" blob described by an ordinary delta, the recipe is checked by
running the player's own code on it (Mods/Enforcer/uirecipe.py) and comparing the package with the dev-built one.
"""
import argparse
import hashlib
import json
import mmap
import os
import re
import shutil
import struct
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
MOD = os.path.join(REPO, "Mods", "Enforcer")
ASSETS = os.path.join(MOD, "assets")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "upktools"))
sys.path.insert(0, MOD)
import gamepaths  # noqa: E402
import install  # noqa: E402
import languages  # noqa: E402
import sourceview  # noqa: E402
import upkinflate  # noqa: E402
import volatile  # noqa: E402

GAME = gamepaths.bl2_root()
TPS = gamepaths.tps_root()
BLOCK = 64
MIN_COPY = 128
MAGIC = b"EFD1"
SEG_RAW = 1 << 20                     # an uncompressed file is described in 1 MiB segments

# shipped files that are ours outright (no TPS bytes): carried in the release as they are
OURS_VERBATIM = ("DLC/Wilhelm/Compat/contver.bin", "DLC/Wilhelm/Compat/Config/WillowDlc.ini")
UI_TARGET = "DLC/Wilhelm/Compat/Content/GD_Wilhelm_UI.upk"
UI_RECIPE = os.path.join(REPO, "work", "ui", "ui_recipe.json")
# the files without which he is not on the roster: the builder reports these apart (assets.SLOT_NEEDS mirrors it)
NEEDED = ("DLC/Wilhelm/Compat/Content/GD_Wilhelm_SF.upk", UI_TARGET, "DLC/Wilhelm/Compat/Content/GD_Wilhelm_Customs.upk",
          "DLC/Wilhelm/Compat/contver.bin", "DLC/Wilhelm/Compat/Config/WillowDlc.ini",
          "DLC/Wilhelm/Compat/Audio/Audio_Banks_wilhelm.pck", "DLC/Wilhelm/Compat/Audio/Audio_Streaming_wilhelm.pck",
          "DLC/Wilhelm/Compat/Audio/English(US)/Audio_Banks_wilhelm.pck",
          "DLC/Wilhelm/Compat/Audio/English(US)/Audio_Streaming_wilhelm.pck")

# --- sources ---------------------------------------------------------------------------------------------------------
# id -> (store, [relative paths, alternatives in order], kind). Order is priority: a block found in several sources is
# credited to the first. No source from BL2's WillowGame/CookedPCConsole: the base game's packages are not the same bytes
# on every store (the Jack mod, 2026-09-22); what they contribute travels as literal bytes (Borderlands 2's, not TPS's).
SOURCES = {}
COOKED = "WillowGame/CookedPCConsole/"


def _src(store, rel, kind, alts=()):
    SOURCES[f"{store}:{rel}"] = (store, [rel] + list(alts), kind)


_src("tps", COOKED + "GD_Enforcer_Streaming_SF.upk", "package")
_src("tps", COOKED + "Startup.upk", "package+swf:UI_HUD.HUD")
for _d in ("Quince", "Marigold", "Petunia", "Crocus"):
    _src("tps", f"DLC/{_d}/Compat/Content/{_d}_Startup_SF.upk", "package")
# TPS's customization packages, one per head / skin: the base game's and every DLC's that has some
for _d, _dir in (("main", COOKED.rstrip("/")),) + tuple((d, f"DLC/{d}/Compat/Content") for d in ("Marigold", "Petunia", "Crocus")):
    _full = os.path.join(TPS, *_dir.split("/"))
    if os.path.isdir(_full):
        for _f in sorted(os.listdir(_full)):
            if _f.startswith("CD_Enforcer_") and _f.endswith(".upk"):
                _src("tps", f"{_dir}/{_f}", "package")
# Borderlands 2 DLC packages (Gaige's: his class, roster movies and customization templates are built on hers)
_src("bl2", "DLC/Tulip/Compat/Content/GD_Tulip_Mechro_Streaming_SF.upk", "package")
_src("bl2", "DLC/Tulip/Compat/Content/Tulip_Startup_SF.upk", "package")
_BL2_CD = os.path.join(GAME, "DLC", "Tulip", "Compat", "Content")
for _f in sorted(os.listdir(_BL2_CD)):
    if _f.startswith("CD_Mechro_") and _f.endswith(".upk"):
        _src("bl2", "DLC/Tulip/Compat/Content/" + _f, "package")
# TPS's audio packs: only the entries (banks, streamed media) our packs are made from
TPS_AUDIO = COOKED + "Audio/"
for _rel in ("Audio_Banks.pck", "Audio_Streaming.pck", "English(US)/Audio_Banks.pck", "English(US)/Audio_Streaming.pck"):
    _src("tps", TPS_AUDIO + _rel, "pck")
TPS_SOUND_BANKS = ("GD_Enforcer_Streaming_SF_SFX", "GD_Enforcer_Streaming_SF_Voice")
# texture caches: only the chunks a texture of the TPS packages above streams from
TPS_TFC_DIRS = [os.path.join(TPS, "WillowGame", "CookedPCConsole")] + \
               [os.path.join(TPS, "DLC", d, "Compat", "Textures") for d in ("Quince", "Marigold", "Petunia", "Crocus")]


def sha1_bytes(b) -> str:
    return hashlib.sha1(b).hexdigest()


def sha1_file(path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def swf_raw_range(pkg: bytes, obj_path: str):
    """(start, length, compressed) of the SwfMovie's body inside an inflated package: its RawData after the 8-byte SWF
    header (upkinflate.swf_body, which returns the bytes; here the place)."""
    p = upkinflate.fstring_len(pkg, 12)
    name_count, name_off, export_count, export_off = struct.unpack_from("<iiii", pkg, p + 4)
    names, q = [], name_off
    for _ in range(name_count):
        s, q = upkinflate._read_name(pkg, q)
        names.append(s)
        q += 8
    exports, q = [], export_off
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
    idx = next(i for i in range(1, export_count + 1) if path(i) == obj_path)
    _o, _n, size, off = exports[idx - 1]
    data = pkg[off:off + size]
    k = data.find(struct.pack("<ii", names.index("RawData"), 0))
    cnt, = struct.unpack_from("<i", data, k + 24)
    start = off + k + 28
    return start + 8, cnt - 8, pkg[start:start + 3] in (b"CFX", b"CWS")


class Source:
    """One of the player's files as the builder sees it: `data` its virtual bytes, `segs` how to get them."""

    def __init__(self, sid, store, rels, kind, picks=None):
        self.id, self.store, self.rels, self.kind = sid, store, rels, kind
        root = TPS if store == "tps" else GAME
        self.path = next((os.path.join(root, *r.split("/")) for r in rels if os.path.isfile(os.path.join(root, *r.split("/")))), None)
        if self.path is None:
            raise FileNotFoundError(f"{sid}: none of {rels}")
        self.size = os.path.getsize(self.path)
        self.segs = []             # [voff, vlen, foff, flen, sha1, codec, extra]
        self.used = set()          # indices of segments a target reads
        self.ids = {}              # pck: segment index -> entry id (the builder finds an entry by id if it moved)
        self.header = None         # package: the summary fields (the builder names what differs in another version)
        self.objects = []          # TPS package: [(voff, size, key, class)] (volatile.exports): the builder's lookup by path
        self.copies = []           # (off, length) of every copy a target makes out of this source
        self.vranges = []          # volatile.volatile_ranges: never copied, left out of an object's sha1
        if kind == "tfc" or kind == "pck":
            # picks: [(file offset, file length)] -> back to back; a tfc chunk is inflated, a pck entry is as it is
            with open(self.path, "rb") as fh:
                mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
            data = bytearray()
            by_place = {v: fid for fid, v in pck_entries(self.path).items()} if kind == "pck" else {}
            for off, size in sorted(picks):
                if kind == "pck":
                    self.ids[len(self.segs)] = by_place[(off, size)]
                raw = mm[off:off + size]
                if kind == "tfc":
                    payload, used = upkinflate.inflate_chunk(raw, 0)
                    if used != size:
                        raise ValueError(f"{sid}: chunk at {off} is {used} B, texture said {size}")
                    self.segs.append([len(data), len(payload), off, size, sha1_bytes(raw), "chunk", None])
                else:
                    payload = raw
                    self.segs.append([len(data), size, off, size, sha1_bytes(raw), "raw", None])
                data += payload
            mm.close()
            self.data = self.match = bytes(data)
            return
        with open(self.path, "rb") as fh:
            raw = fh.read()
        self.sha1 = sha1_bytes(raw)
        whole = upkinflate.unwrap_whole_file(raw)
        if whole is not raw:                  # one FCompressedChunk around an ordinary package: a segment per block
            tag, bsz, csz, usz = struct.unpack_from("<IIII", raw, 0)
            nblk = (usz + bsz - 1) // bsz
            q, voff = 16 + 8 * nblk, 0
            for k in range(nblk):
                bcs, bus = struct.unpack_from("<II", raw, 16 + 8 * k)
                self.segs.append([voff, bus, q, bcs, sha1_bytes(raw[q:q + bcs]), "lzo", None])
                voff += bus
                q += bcs
            if upkinflate.package_chunks(whole)[1]:
                raise ValueError(f"{sid}: a whole-file compressed package with compressed chunks inside")
            data = whole
        else:
            cflags_pos, chunks = upkinflate.package_chunks(raw)
            if not chunks:
                data = raw
                for p in range(0, len(raw), SEG_RAW):
                    n = min(SEG_RAW, len(raw) - p)
                    self.segs.append([p, n, p, n, sha1_bytes(raw[p:p + n]), "raw", None])
            else:
                data = upkinflate.inflate_package(raw)
                header_end = min(uo for uo, us, co, cs in chunks)
                first_co = min(co for uo, us, co, cs in chunks)
                self.segs.append([0, header_end, 0, first_co, sha1_bytes(raw[:first_co]), "summary", [cflags_pos, len(chunks)]])
                for uo, us, co, cs in sorted(chunks):
                    self.segs.append([uo, us, co, cs, sha1_bytes(raw[co:co + cs]), "chunk", None])
        self.header = sourceview.header_fields(data if whole is not raw else raw)
        if kind.startswith("package+swf:"):
            start, length, compressed = swf_raw_range(data, kind.split(":", 1)[1])
            body = zlib.decompress(data[start:start + length]) if compressed else data[start:start + length]
            self.segs.append([len(data), len(body), None, None, None, "zlib" if compressed else "copy", [start, length]])
            data = data + body
        self.data = data
        self.match = data          # what the copy index sees (volatile.py: the bytes another cook regenerates scrambled)
        if store == "tps":
            self.objects = volatile.exports(data)[0]
            ranges = volatile.volatile_ranges(data)
            self.vranges = ranges
            if ranges:
                self.match = volatile.scrambled(data, ranges)

    def mark(self, off, length):
        """The segments a copy of [off, off + length) reads, and what those read in turn (a zlib segment its range)."""
        lo, hi = 0, len(self.segs) - 1
        while lo < hi:                                  # the last segment starting at or before off
            mid = (lo + hi + 1) // 2
            if self.segs[mid][0] <= off:
                lo = mid
            else:
                hi = mid - 1
        k, end = lo, off + length
        while k < len(self.segs) and self.segs[k][0] < end:
            if k not in self.used:
                self.used.add(k)
                if self.segs[k][5] in ("zlib", "copy"):
                    self.mark(*self.segs[k][6])
            k += 1

    def describe(self):
        """The manifest's entry: the segments targets read, each with the sha1 of its bytes on disk and of its
        decompressed bytes ("vsha1": the builder's check when the player's file stores the same content another way,
        sourceview.py), a pack's entry ids, a package's name-table offset and summary fields."""
        used = sorted(self.used)
        segs = [self.segs[k] for k in used]
        out = {"store": self.store, "paths": self.rels, "kind": self.kind.split(":", 1)[0], "size": self.size,
               "virtual": len(self.data), "segments": segs,
               "vsha1": [sha1_bytes(self.data[sg[0]:sg[0] + sg[1]]) for sg in segs]}
        if self.ids:
            out["ids"] = [self.ids.get(k) for k in used]
        if self.header:
            out["header"] = {k: v for k, v in self.header.items() if k != "chunks"}
            out["name_offset"] = self.header["name_offset"]
        if self.objects:
            # the objects copies read from, by path, with the sha1 of their bytes: a player whose file is another cook
            # of the same data (other block layout, regenerated IDs) still has these, found by path and checked whole
            spans = sorted(self.copies)
            objs, k = [], 0
            for voff, size, key, _cls in sorted(self.objects):
                while k < len(spans) and spans[k][0] + spans[k][1] <= voff:
                    k += 1
                j = k
                while j < len(spans) and spans[j][0] < voff + size:
                    if spans[j][0] + spans[j][1] > voff:
                        # a material's regenerated bytes (never copied) are zeros in its sha1, listed relative to it
                        vr = [[x - voff, y - voff] for x, y in self.vranges if x < voff + size and y > voff]
                        body = bytearray(self.data[voff:voff + size])
                        for x, y in vr:
                            body[x:y] = bytes(y - x)
                        objs.append([voff, size, key, sha1_bytes(body)] + ([vr] if vr else []))
                        break
                    j += 1
            out["objects"] = objs
        return out


# --- picking chunks / entries ------------------------------------------------------------------------------------------
def texture_names(targets) -> set:
    """Leaf names of every Texture2D in our package targets."""
    from upk_dump_props import Pkg
    out = set()
    for rel, path in targets:
        if path and path.endswith(".upk"):
            k = Pkg(path)
            out |= {k.exports[i - 1][3] for i in range(1, len(k.exports) + 1) if k.class_of(i).endswith("Texture2D")}
    return out


def tfc_references(sources, wanted: set):
    """{tfc relative path: {(file offset, size)}} over every streamed mip of the textures in the TPS packages: the chunks
    a texture of ours can have been inlined from. The Startup packages hold thousands of textures: only those whose
    name one of ours carries (the power core's, the Startup FX the gate copies, the HUD's)."""
    from upk_reinline_from_tps import parse_texture
    from upk_dump_props import Pkg
    refs = {}
    tmp = os.path.join(os.environ.get("TEMP", "."), "enforcer_delta_src.tmp")
    for s in sources:
        if s.store != "tps" or not s.kind.startswith("package"):
            continue
        startup = "Startup" in s.id
        with open(tmp, "wb") as fh:
            fh.write(s.data)
        k = Pkg(tmp)
        for i in range(1, len(k.exports) + 1):
            if not k.class_of(i).endswith("Texture2D"):
                continue
            if startup and k.exports[i - 1][3] not in wanted:
                continue
            _, _, tfc, mips, _ = parse_texture(k, i)
            if not tfc:
                continue
            for flags, elems, sod, off, payload, sx, sy in mips:
                if payload is None and elems > 0 and not flags & 0x20:
                    for d in TPS_TFC_DIRS:
                        cand = os.path.join(d, tfc + ".tfc")
                        if os.path.isfile(cand):
                            rel = os.path.relpath(cand, TPS).replace(os.sep, "/")
                            refs.setdefault(rel, set()).add((off, sod))
                            break
    if os.path.exists(tmp):
        os.remove(tmp)
    return refs


def pck_entries(path):
    """{id: (file offset, size)} over a Wwise file package's banks and streamed files."""
    with open(path, "rb") as fh:
        head = fh.read(28)
        magic, hdr, ver, langsz, bnksz, sndsz, extsz = struct.unpack_from("<4sIIIIII", head, 0)
        assert magic == b"AKPK"
        fh.seek(28 + langsz)
        tables = fh.read(bnksz + sndsz)
    out = {}
    for base in (0, bnksz):
        n = struct.unpack_from("<I", tables, base)[0]
        for k in range(n):
            fid, blk, fsize, start, lang = struct.unpack_from("<IIIII", tables, base + 4 + 20 * k)
            out[fid] = (start * blk, fsize)
    return out


def pck_picks(targets):
    """{tps pck source id: [(offset, size)]}: every entry of TPS's packs whose id one of our packs carries, and TPS's own
    banks for GD_Enforcer_Streaming_SF (ours are those, renamed and re-routed)."""
    from wwise_bank_tool import fnv1_32
    want = {fnv1_32(n) for n in TPS_SOUND_BANKS}
    for rel, path in targets:
        if rel.endswith(".pck"):
            want |= set(pck_entries(path))
    picks = {}
    for sid, (store, rels, kind) in SOURCES.items():
        if kind != "pck":
            continue
        full = os.path.join(TPS, *rels[0].split("/"))
        if not os.path.isfile(full):
            continue
        ent = pck_entries(full)
        picks[sid] = sorted({ent[i] for i in want if i in ent})
    return picks


# --- runs that are not content ---------------------------------------------------------------------------------
_NAME_ENTRY = re.compile(rb"([\x02-\x7f])\x00\x00\x00([A-Za-z0-9_]+)\x00[\x00-\xff]{8}", re.S)
_NAME_HEAD = re.compile(rb"(?:[A-Za-z0-9_]*\x00)?[\x00-\xff]{0,8}", re.S)       # the end of an entry cut by the run
_NAME_TAIL = re.compile(rb"[\x00-\xff]{0,4}(?:[A-Za-z0-9_]+(?:\x00[\x00-\xff]{0,7})?)?", re.S)   # an entry's start


def _names_only(b: bytes) -> bool:
    """The run is a stretch of a package's name table (FString length, identifier, NUL, 8 flag bytes per entry, partial
    entries at its two ends): identifiers our own objects are named by (a DLC cosmetic's definition name, 0.9.2:
    GD_Wilhelm_Customs's name table runs Head_Ma_Enf01..08 in TPS's sorted order), not content."""
    for h in range(0, min(len(b), 80)):
        if not _NAME_HEAD.fullmatch(b, 0, h):
            continue
        p, n = h, 0
        while True:
            m = _NAME_ENTRY.match(b, p)
            if m is None or m.group(1)[0] != len(m.group(2)) + 1:
                break
            p, n = m.end(), n + 1
        if n >= 2 and _NAME_TAIL.fullmatch(b, p):
            return True
    return False


def _flat_blocks(b: bytes) -> bool:
    """Flat-colour texture data: at some 8-byte phase the run is at most 4 distinct DXT blocks (a black mip's solid
    00000000aaaaaaaa, matched in a DLC texture cache too)."""
    for ph in range(8):
        units = {b[k:k + 8] for k in range(ph, len(b) - 7, 8)}
        if len(units) <= 4:
            return True
    return False


def trivial_run(b: bytes) -> bool:
    """A run of TPS bytes that is not content (build_release.py's check; delta_make's base-only choice)."""
    return _names_only(b) or _flat_blocks(b)


# --- matching ------------------------------------------------------------------------------------------------------
class Index:
    """Every source's 64-byte blocks at a 64-byte stride. A block is kept with up to CANDIDATES places (in source order):
    a block common to many files (padding, a shared header) whose first place only matches briefly must not hide the
    place where the long run is."""
    CANDIDATES = 4

    def __init__(self, sources):
        self.sources = sources
        self.map = {}
        self.more = {}               # key -> further (si, p) places, past the first
        t0 = time.time()
        m, more = self.map, self.more
        for si, s in enumerate(sources):
            d = s.match
            for p in range(0, len(d) - BLOCK + 1, BLOCK):
                key = hash(d[p:p + BLOCK])
                if key not in m:
                    m[key] = (si, p)
                else:
                    extra = more.setdefault(key, [])
                    if len(extra) < self.CANDIDATES - 1 and m[key][0] != si and all(e[0] != si for e in extra):
                        extra.append((si, p))
        print(f"   index: {len(m)} blocks from {len(sources)} sources in {time.time() - t0:.0f}s", flush=True)

    def find_all(self, t, p):
        key = hash(t[p:p + BLOCK])
        hit = self.map.get(key)
        if hit is None:
            return []
        block = t[p:p + BLOCK]
        return [(si, q) for si, q in [hit] + self.more.get(key, []) if self.sources[si].match[q:q + BLOCK] == block]

    def find(self, t, p):
        hits = self.find_all(t, p)
        return hits[0] if hits else None

    def best(self, t, p, lit, allow=None):
        """(si, start, source offset, length) of the longest match through t[p], or None; allow: the source indices
        that may be used (None: all)."""
        out = None
        for si, q in self.find_all(t, p):
            if allow is not None and si not in allow:
                continue
            start, soff, length = extend(t, p, self.sources[si].match, q, lit)
            if out is None or length > out[3]:
                out = (si, start, soff, length)
        return out


def extend(t, p, s, q, lit_start):
    """Grow a match around t[p]==s[q]: back to lit_start at most, forward as far as it holds."""
    n, m = len(t), len(s)
    e = BLOCK
    step = 1 << 16
    while step >= 1:
        while p + e + step <= n and q + e + step <= m and t[p + e:p + e + step] == s[q + e:q + e + step]:
            e += step
        step >>= 1
    b = 0
    step = 1 << 12
    while step >= 1:
        while p - b - step >= lit_start and q - b - step >= 0 and t[p - b - step:p - b] == s[q - b - step:q - b]:
            b += step
        step >>= 1
    return p - b, q - b, e + b


def make_delta(t, index, allow=None):
    """[("copy", si, off, len) | ("lit", start, len)] covering t (copies only out of `allow`'s sources, when given)."""
    ops = []
    n = len(t)
    p = lit = 0
    while p + BLOCK <= n:
        hit = index.best(t, p, lit, allow)
        if hit is None:
            p += 1
            continue
        si, start, soff, length = hit
        if length < MIN_COPY:
            p += 1
            continue
        if start > lit:
            ops.append(("lit", lit, start - lit))
        ops.append(("copy", si, soff, length))
        p = lit = start + length
    if lit < n:
        ops.append(("lit", lit, n - lit))
    return ops


def encode(ops, t, src_ids) -> bytes:
    out = bytearray()
    for op in ops:
        if op[0] == "lit":
            _, start, length = op
            out += b"L" + struct.pack("<I", length) + t[start:start + length]
        else:
            _, si, off, length = op
            out += b"C" + struct.pack("<HQI", src_ids[si], off, length)
    return MAGIC + zlib.compress(bytes(out), 9)


def delta_name(rel: str) -> str:
    return rel.replace("/", "__").replace("(", "").replace(")", "") + ".delta"


def groups(sources):
    """(name, target predicate, source ids): one index per group keeps memory sane."""
    tfcs = [sid for sid, v in sources.items() if v.kind == "tfc"]
    pcks = [sid for sid, v in sources.items() if v.kind == "pck"]
    tps_cd = [sid for sid in sources if "/CD_Enforcer_" in sid]
    bl2_cd = [sid for sid in sources if "/CD_Mechro_" in sid]
    startups = [sid for sid in sources if "_Startup_SF" in sid or sid.endswith("/Startup.upk")]
    streaming = ["tps:" + COOKED + "GD_Enforcer_Streaming_SF.upk", "bl2:DLC/Tulip/Compat/Content/GD_Tulip_Mechro_Streaming_SF.upk"]
    main = streaming + startups + [s for s in tps_cd if "_Default_SF" in s or "BanditA" in s] + bl2_cd + tfcs
    customs = tps_cd + bl2_cd + startups + tfcs + streaming
    return [
        # his roster files from the Pre-Sequel's base game only (0.9.2): a player without one of its DLC still gets
        # him; only the heads / skins made from that DLC's files are left out. Base sources first everywhere else too,
        # so a head / skin needs a DLC only for what is in that DLC alone (a block is credited to the first source).
        ("roster", lambda rel: rel in ROSTER_BASE_ONLY, base_first([s for s in dict.fromkeys(main + customs) if not tps_dlc(s)])),
        ("audio", lambda rel: rel.endswith(".pck"), pcks),
        ("ui-input", lambda rel: rel == "ui-input", ["tps:" + COOKED + "Startup.upk", "tps:" + COOKED + "GD_Enforcer_Streaming_SF.upk"]
         + [s for s in tfcs if "/CookedPCConsole/" in s] + ["bl2:DLC/Tulip/Compat/Content/Tulip_Startup_SF.upk",
                                                           "bl2:DLC/Tulip/Compat/Content/GD_Tulip_Mechro_Streaming_SF.upk"]),
        ("customs", lambda rel: "/CD_Wilhelm_" in rel or rel.endswith("/GD_Wilhelm_Customs.upk"), base_first(customs)),
        ("main", lambda rel: True, base_first(main)),
    ]


def tps_dlc(sid: str) -> bool:
    """A source in one of the Pre-Sequel's DLC folders (a player may not have it)."""
    return sid.startswith("tps:DLC/")


def base_first(sids: list) -> list:
    """The same sources, the Pre-Sequel's DLC ones last (stable otherwise)."""
    return sorted(sids, key=tps_dlc)


# the roster files a player without any Pre-Sequel DLC must still be able to build (build_release.py checks it)
ROSTER_BASE_ONLY = ("DLC/Wilhelm/Compat/Content/GD_Wilhelm_SF.upk", "DLC/Wilhelm/Compat/Content/GD_Wilhelm_Customs.upk")


def dlc_content(t, ops, index) -> list:
    """Runs of MIN_COPY+ bytes in the literals of `ops` that a source of `index` has and that are content (not
    trivial_run): what a base-only delta would ship of TPS's. Returns ["@offset: n bytes of <source>"]."""
    found = []
    for op in ops:
        if op[0] != "lit" or op[2] < MIN_COPY:
            continue
        _, start, length = op
        seg = t[start:start + length]
        p = 0
        while p + BLOCK <= len(seg):
            hit = index.best(seg, p, 0)
            if hit is None:
                p += 1
                continue
            si, s0, _soff, n = hit
            if n >= MIN_COPY and not trivial_run(seg[s0:s0 + n]):
                found.append(f"@{start + s0}: {n} bytes of {index.sources[si].rels[0]}")
            p = max(p + 1, s0 + n)
    return found


# --- the UI package's recipe -----------------------------------------------------------------------------------------
def ui_input():
    """(input blob bytes, recipe dict) from tools/wilhelm_ui.py's record."""
    if not os.path.isfile(UI_RECIPE):
        raise SystemExit(f"{UI_RECIPE} missing: run python tools/wilhelm_ui.py first (it records its recipe)")
    with open(UI_RECIPE, encoding="utf-8") as fh:
        rec = json.load(fh)
    blob_path = UI_RECIPE[:-5] + ".bin"
    with open(blob_path, "rb") as fh:
        blob = fh.read()
    return blob, rec


def check_ui(blob: bytes, rec: dict, target: bytes) -> None:
    import uirecipe
    t0 = time.time()
    data = uirecipe.build(blob, rec)
    if data != target:
        n = next((i for i in range(min(len(data), len(target))) if data[i] != target[i]), min(len(data), len(target)))
        raise SystemExit(f"the UI recipe does not rebuild {UI_TARGET}: {len(data)} B vs {len(target)} B, first difference at {n}")
    print(f"   UI recipe rebuilds the package byte for byte ({time.time() - t0:.1f}s in the player's code)")


# --- the other languages (Mods/Enforcer/languages.py) ------------------------------------------------------------------
VOICE_RECIPE = os.path.join(REPO, "work", "audio", "voice_recipe.json")


def tps_build() -> dict:
    """The Steam build of the Pre-Sequel the release is made from (named in the builder's message for another
    version)."""
    acf = os.path.join(os.path.dirname(os.path.dirname(TPS)), "appmanifest_261640.acf")
    try:
        with open(acf, encoding="utf-8", errors="replace") as fh:
            m = re.search(r'"buildid"\s+"(\d+)"', fh.read())
        return {"steam": m.group(1)} if m else {}
    except OSError:
        return {}


def voice_recipe() -> dict:
    """tools/wilhelm_audio.py's record of the English voice bank's edits, for the other languages' packs."""
    if not os.path.isfile(VOICE_RECIPE):
        raise SystemExit(f"{VOICE_RECIPE} missing: run python tools/wilhelm_audio.py first (it records the recipe)")
    with open(VOICE_RECIPE, encoding="utf-8") as fh:
        return json.load(fh)


def check_languages(manifest: dict) -> None:
    """The player's code for the other languages' voice (languages.build_voice) run on this machine's English(US) TPS
    files must rebuild the release's English pair byte for byte: the same steps, in the same order, as
    wilhelm_audio.py's."""
    want = {e["path"].rsplit("/", 1)[1]: e["sha1"] for e in manifest["targets"] if "/Audio/English(US)/" in e["path"]}
    if len(want) != 2:
        print("   (no English(US) voice pair in this manifest: the languages check is skipped)")
        return
    t0 = time.time()
    banks, streams, note = languages.build_voice(TPS, languages.VOICE_LANG, manifest["voice"])
    got = {languages.VOICE_FILES[0]: sha1_bytes(banks), languages.VOICE_FILES[1]: sha1_bytes(streams)}
    if got != want:
        raise SystemExit(f"languages.build_voice does not rebuild the English voice pair: {got} vs {want}")
    print(f"   other languages: the player's voice builder rebuilds the English pair byte for byte ({note}, "
          f"{time.time() - t0:.1f}s)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=ASSETS)
    ap.add_argument("--version", default=None)
    ap.add_argument("--only", default=None)
    args = ap.parse_args()
    if args.version is None:
        import re
        with open(os.path.join(MOD, "__init__.py"), encoding="utf-8") as fh:
            args.version = re.search(r'__version__ = "([^"]+)"', fh.read()).group(1)
    t0 = time.time()
    all_targets = [(rel, path) for rel, path in install.outputs() if not args.only or args.only in rel]
    if args.only is None and os.path.isdir(args.out):
        for f in os.listdir(args.out):                     # a full run: nothing stale stays behind
            if f.endswith(".delta") or f.startswith("DLC__") or f in ("assets_manifest.json", "ui_recipe.json"):
                os.remove(os.path.join(args.out, f))
    os.makedirs(args.out, exist_ok=True)
    loaded = {}
    for sid, (store, rels, kind) in list(SOURCES.items()):
        if kind == "pck":
            continue
        try:
            loaded[sid] = Source(sid, store, rels, kind)
        except FileNotFoundError as e:
            print(f"   (no source {e})")
    print(f"{len(loaded)} package sources loaded ({sum(len(x.data) for x in loaded.values()) / 1e6:.0f} MB) in {time.time() - t0:.0f}s", flush=True)
    for rel, chunks in sorted(tfc_references(loaded.values(), texture_names(install.outputs())).items()):
        sid = "tps:" + rel
        SOURCES[sid] = ("tps", [rel], "tfc")
        loaded[sid] = Source(sid, "tps", [rel], "tfc", chunks)
        print(f"   {rel}: {len(chunks)} chunks, {len(loaded[sid].data) / 1e6:.1f} MB inflated")
    for sid, picks in pck_picks(all_targets).items():
        store, rels, kind = SOURCES[sid]
        loaded[sid] = Source(sid, store, rels, kind, picks)
        print(f"   {rels[0]}: {len(picks)} entries, {len(loaded[sid].data) / 1e6:.1f} MB")

    manifest = {"format": 1, "version": args.version, "block": BLOCK, "sources": {}, "targets": [],
                "tps_build": tps_build(), "voice": voice_recipe()}
    if args.only:                                          # a partial run keeps the other targets' entries
        try:
            with open(os.path.join(args.out, "assets_manifest.json"), encoding="utf-8") as fh:
                old = json.load(fh)
            manifest["targets"] = [e for e in old["targets"] if args.only not in e["path"]]
            manifest["sources"] = old["sources"]
        except (OSError, ValueError):
            pass
    report = []
    jobs = [(rel, path) for rel, path in all_targets if rel != UI_TARGET]
    ui = next(((rel, path) for rel, path in all_targets if rel == UI_TARGET), None)
    ui_blob = ui_rec = None
    if ui:
        ui_blob, ui_rec = ui_input()
        jobs.append(("ui-input", None))
    done = set()
    for gname, pred, sids in groups(loaded):
        todo = [(rel, path) for rel, path in jobs if rel not in done and pred(rel)]
        if not todo:
            continue
        sources = [loaded[sid] for sid in sids if sid in loaded]
        print(f"== group {gname}: {len(todo)} targets, {len(sources)} sources ({sum(len(s.data) for s in sources) / 1e6:.0f} MB)", flush=True)
        index = Index(sources)
        for rel, path in todo:
            done.add(rel)
            if rel == "ui-input":
                t = ui_blob
            else:
                with open(path, "rb") as fh:
                    t = fh.read()
            entry = {"path": rel, "size": len(t), "sha1": sha1_bytes(t)}
            if rel in OURS_VERBATIM:
                name = rel.replace("/", "__")
                shutil.copyfile(path, os.path.join(args.out, name))
                entry["file"] = name
                report.append((rel, len(t), len(t), "ours"))
            else:
                t1 = time.time()
                ops = make_delta(t, index)
                if any(op[0] == "copy" and tps_dlc(sources[op[1]].id) for op in ops):
                    # a Pre-Sequel DLC's bytes: needed only when the base game's sources cannot stand in without TPS
                    # content landing in our literals (most such runs are name-table stretches every package shares)
                    base = {si for si, s in enumerate(sources) if not tps_dlc(s.id)}
                    alt = make_delta(t, index, base)
                    dirty = dlc_content(t, alt, index)
                    if not dirty:
                        ops = alt
                    elif rel in ROSTER_BASE_ONLY:
                        raise SystemExit(f"{rel} needs Pre-Sequel DLC bytes: {dirty[:3]}")
                used, lit = {}, 0
                for op in ops:
                    if op[0] == "lit":
                        lit += op[2]
                    else:
                        _, si, off, length = op
                        used[si] = used.get(si, 0) + length
                        sources[si].mark(off, length)
                        sources[si].copies.append((off, length))
                src_ids = {si: k for k, si in enumerate(sorted(used))}
                blob = encode(ops, t, src_ids)
                name = delta_name(rel)
                with open(os.path.join(args.out, name), "wb") as fh:
                    fh.write(blob)
                entry["delta"] = name
                entry["sources"] = [sources[si].id for si in sorted(used)]
                entry["literal"] = lit
                top = ", ".join(f"{sources[si].rels[0].split('/')[-1]} {n / 1e6:.1f}MB" for si, n in sorted(used.items(), key=lambda kv: -kv[1])[:3])
                report.append((rel, len(t), lit, f"delta {len(blob)} B, {len(ops)} ops, {time.time() - t1:.0f}s; {top}"))
            if rel == "ui-input":
                with open(ui[1], "rb") as fh:
                    target = fh.read()
                check_ui(t, ui_rec, target)
                with open(os.path.join(args.out, "ui_recipe.json"), "w", encoding="utf-8") as fh:
                    json.dump(ui_rec, fh, separators=(",", ":"))
                entry = {"path": UI_TARGET, "size": len(target), "sha1": sha1_bytes(target), "recipe": "ui",
                         "recipe_file": "ui_recipe.json", "input": {k: entry[k] for k in ("size", "sha1", "delta", "sources", "literal")}}
            entry["needed"] = entry["path"] in NEEDED
            manifest["targets"] = [e for e in manifest["targets"] if e["path"] != entry["path"]] + [entry]
        del index
    for s in loaded.values():
        if s.used:
            manifest["sources"][s.id] = s.describe()
    manifest["targets"].sort(key=lambda e: (not e["needed"], e["path"]))
    check_languages(manifest)
    with open(os.path.join(args.out, "assets_manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    print(f"{chr(10)}{'target':72s} {'size':>11s} {'ours':>10s}")
    for rel, size, lit, note in report:
        print(f"{rel:72s} {size:>11d} {lit:>10d}  {note}")
    shipped = sum(os.path.getsize(os.path.join(args.out, f)) for f in os.listdir(args.out))
    print(f"{chr(10)}{len(report)} targets, {sum(r[1] for r in report) / 1e6:.1f} MB built, {shipped / 1e6:.1f} MB of deltas + own "
          f"files; {len(manifest['sources'])} sources needed; {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
