"""
Wwise SoundBank (.bnk, version 62 as shipped by BL2 and TPS) and file package
(.pck, AKPK v1) reader/writer: merge banks, remap bus ids, rename banks, and
rebuild pck files with extra banks / streamed .wem files.

Why: BL2 loads the bank named `<seek-free package file>_SFX` (and, from the
language folder, `<file>_Voice`) whenever it loads that package; for
GD_Tulip_Mechro_Streaming_SF that is bank 3022348129 / 537379898 inside
DLC/Tulip/Compat/Audio/Audio_Banks_tulip.pck. TPS's Digi-Jack sounds live in
Quince_Doppel_Streaming_SF_SFX / _Voice. While our streaming package ships
under Tulip's file name, the simplest way to get Jack's events loaded is to
merge the Quince banks' objects and media into Tulip's two banks (event ids are
FNV hashes of the Wwise event names, so the sets are disjoint).

Bank layout (all little endian):
    chunks of  fourcc, u32 size, payload
    BKHD  u32 version, u32 bankId, ...
    DIDX  n x (u32 sourceId, u32 offsetInDATA, u32 size)
    DATA  the embedded media, addressed by DIDX
    HIRC  u32 count, count x (u8 type, u32 size, u32 id, body[size-4])
    STID  u32 stringType, u32 count, count x (u32 bankId, u8 len, name)
    Sound (HIRC type 2) body: u32 pluginId, u32 streamType, u32 sourceId,
        u32 fileId (= bank id for in-bank media), [u32 offset, u32 size when
        streamType == 0; the offset is absolute in the .bnk, i.e. DATA
        payload start + DIDX offset], u8 bits, then the node params.
pck layout:
    'AKPK' u32 headerSize u32 version(1) u32 langMapSize u32 bankTableSize
    u32 soundTableSize u32 externalsSize, language map, bank table, sound
    table, externals (u32 0), then the file bodies back to back (blockSize 1,
    startBlock == absolute offset). Tables are sorted by id.

Usage:
    python wwise_bank_tool.py roundtrip <file.pck>...      parse + rebuild, must be byte-identical
    python wwise_bank_tool.py info <file.pck|file.bnk>
"""
from __future__ import annotations

import os
import struct
import sys
from collections import OrderedDict

HIRC_TYPES = {1: "Settings", 2: "Sound", 3: "Action", 4: "Event", 5: "RandomSequence", 6: "Switch", 7: "ActorMixer",
              8: "Bus", 9: "LayerContainer", 10: "MusicSegment", 11: "MusicTrack", 12: "MusicSwitch", 13: "MusicRandSeq",
              14: "Attenuation", 15: "DialogueEvent", 16: "MotionBus", 17: "MotionFX", 18: "Effect", 19: "AuxBus"}


HIRC_ACTOR_MIXER = 7
HIRC_ROUTABLE = (5, 6, 7, 9)     # random/sequence, switch, actor-mixer, layer: NodeBaseParams first in the body
PROP_VOLUME = 0

# Where Jack's voice goes in Borderlands 2 (every language). Measured 2026-09-29: TPS hangs his voice off actor-mixer
# 0x110ae96e (Volume -4, bus 0x1ab4bffe at -3 dB in BL2: -7 dB under Gaige), with the spoken lines in its child
# 0x2d0c9777 on 0x17c6e01b, Axton's callouts sub-bus. 0.9.9 put both on Gaige's voice bus 0x1deae246 at 0 dB so the
# Player Callouts setting stopped silencing him; but players who turn callouts off want him quiet like everyone else
# (2026-10-01). Every base character sends its spoken lines to a callouts sub-bus (muted by the player_callouts state)
# and its grunts to that sub-bus's parent; Gaige alone has none. So the spoken lines go to Maya's callouts sub-bus
# 0x1eeeaff5 (byte-identical to Axton's but for its parent and state object, and 0 dB down its chain, so his level is
# unchanged) and the rest stays on Gaige's bus. The Digi-Jacks' own voice routes are left as they are.
GAIGE_VOICE_BUS = 0x1DEAE246
CALLOUTS_VOICE_BUS = 0x1EEEAFF5
JACK_VOICE_ROUTES = {0x110AE96E: (GAIGE_VOICE_BUS, 0.0),        # actor-mixer -> (bus, Volume or None to leave it)
                     0x2D0C9777: (CALLOUTS_VOICE_BUS, None)}
# His skill quotes are not under 0x2d0c9777 but straight under the voice root with his grunts, as in TPS, so the setting
# muted every other line and not these (user, 2026-10-01): one switch container each, sent to the callouts sub-bus too.
# Leadership, Promote the Ranks, Compound Interest, Money Is Power, Sponsored By (its graph speaks the ReverseEng line)
# and the four action-skill reacts. The grunts (pain, death, jump, land, melee, breathing) stay on Gaige's bus, and
# Inspire's two lines keep their own echo bus 0x738e301 (state-driven, -96.3 dB until raised).
JACK_CALLOUT_CONTAINERS = (0x3D48510C, 0x162AD2F4, 0x27ED52A1, 0x3E81A904, 0x280021F7,     # Promote, CompoundInt, Leadership,
                           0x0D56FA54, 0x2199ECA9, 0x1D05B622, 0x08707A4E)                 # MoneyIsPower, ReverseEng; AskillReact x4


def fnv1_32(s: str) -> int:
    """Wwise ShortID of a name (FNV-1 32-bit over the lower-cased name)."""
    h = 2166136261
    for ch in s.lower().encode():
        h = ((h * 16777619) & 0xFFFFFFFF) ^ ch
    return h


# ------------------------------------------------------------------------------- banks
class Bank:
    def __init__(self, data: bytes):
        self.sections: list[list] = []          # [tag, payload] in file order; DIDX/DATA/HIRC/STID are regenerated
        self.media: OrderedDict[int, tuple[int, bytes]] = OrderedDict()   # sourceId -> (original offset, bytes)
        self.objects: list[list] = []           # [type, id, body]
        self.stid_type = 0
        self.stid: OrderedDict[int, str] = OrderedDict()
        p = 0
        data_payload = b""
        didx = []
        while p + 8 <= len(data):
            tag = data[p:p + 4]
            size = struct.unpack_from("<I", data, p + 4)[0]
            payload = data[p + 8:p + 8 + size]
            self.sections.append([tag, payload])
            if tag == b"DIDX":
                didx = [struct.unpack_from("<III", payload, 12 * k) for k in range(size // 12)]
            elif tag == b"DATA":
                data_payload = payload
            elif tag == b"HIRC":
                n = struct.unpack_from("<I", payload, 0)[0]
                q = 4
                for _ in range(n):
                    t = payload[q]
                    osize, oid = struct.unpack_from("<II", payload, q + 1)
                    self.objects.append([t, oid, payload[q + 9:q + 5 + osize]])
                    q += 5 + osize
                assert q == len(payload), "HIRC size mismatch"
            elif tag == b"STID":
                self.stid_type, n = struct.unpack_from("<II", payload, 0)
                q = 8
                for _ in range(n):
                    bid = struct.unpack_from("<I", payload, q)[0]
                    ln = payload[q + 4]
                    self.stid[bid] = payload[q + 5:q + 5 + ln].decode("latin1")
                    q += 5 + ln
            p += 8 + size
        assert p == len(data), "trailing bytes after the last chunk"
        for sid, off, ln in didx:
            self.media[sid] = (off, data_payload[off:off + ln])
        self._data_len = len(data_payload)

    #; header -------------------------------------------------------------------
    @property
    def bkhd(self) -> bytes:
        return next(pl for tag, pl in self.sections if tag == b"BKHD")

    @property
    def version(self) -> int:
        return struct.unpack_from("<I", self.bkhd, 0)[0]

    @property
    def bank_id(self) -> int:
        return struct.unpack_from("<I", self.bkhd, 4)[0]

    @property
    def name(self) -> str | None:
        return self.stid.get(self.bank_id)

    def rename(self, new_name: str) -> None:
        """Give the bank a new name/id (BKHD id + STID entry + in-bank media fileIds)."""
        old, new = self.bank_id, fnv1_32(new_name)
        for sec in self.sections:
            if sec[0] == b"BKHD":
                sec[1] = sec[1][:4] + struct.pack("<I", new) + sec[1][8:]
        self.stid = OrderedDict((new if k == old else k, new_name if k == old else v) for k, v in self.stid.items())
        for obj in self.objects:
            if obj[0] == 2 and struct.unpack_from("<I", obj[2], 12)[0] == old:
                obj[2] = obj[2][:12] + struct.pack("<I", new) + obj[2][16:]

    #; sounds -------------------------------------------------------------------
    def data_start(self) -> int:
        """Absolute offset of the DATA payload in the bank file; Sound bodies address in-bank media from there."""
        pos = 0
        for tag, pl in self.sections:
            if tag == b"DATA":
                return pos + 8
            pos += 8 + (12 * len(self.media) if tag == b"DIDX" else len(pl))
        return pos

    def sounds(self):
        """(id, pluginId, streamType, sourceId, fileId, offset|None, size|None) for every Sound object."""
        for t, oid, body in self.objects:
            if t != 2:
                continue
            plugin, stype, src, fid = struct.unpack_from("<IIII", body, 0)
            if stype == 0:
                off, size = struct.unpack_from("<II", body, 16)
                yield oid, plugin, stype, src, fid, off, size
            else:
                yield oid, plugin, stype, src, fid, None, None

    def streamed_file_ids(self) -> set[int]:
        return {s[4] for s in self.sounds() if s[2] != 0}

    def validate(self) -> list[str]:
        """Consistency: in-bank sounds must point at their DIDX entry, ids must be unique."""
        problems = []
        seen = set()
        for t, oid, body in self.objects:
            if oid in seen:
                problems.append(f"duplicate object id {oid} ({HIRC_TYPES.get(t, t)})")
            seen.add(oid)
        for oid, plugin, stype, src, fid, off, size in self.sounds():
            if stype == 0 and (plugin & 0xF) == 1:      # codec sources only; generators (silence, tone) carry no media
                if src not in self.media:
                    problems.append(f"sound {oid}: in-bank source {src} missing from DIDX")
                elif (self.data_start() + self.media[src][0], len(self.media[src][1])) != (off, size):
                    problems.append(f"sound {oid}: DIDX says {self.data_start() + self.media[src][0]}/{len(self.media[src][1])}, body says {off}/{size}")
                if fid != self.bank_id:
                    problems.append(f"sound {oid}: in-bank fileId {fid} != bank id {self.bank_id}")
        return problems

    #; editing ------------------------------------------------------------------
    def relayout_media(self, align: int = 16) -> None:
        """Re-pack DATA back to back (16-byte aligned) and point the Sound bodies at the new offsets."""
        off = 0
        new = OrderedDict()
        for sid, (_, blob) in self.media.items():
            new[sid] = (off, blob)
            off += len(blob)
            off = (off + align - 1) // align * align
        self.media = new
        self._data_len = None      # the original DATA length no longer applies
        if self.media and not any(tag == b"DIDX" for tag, _ in self.sections):
            # a bank that had no embedded media (Tulip's Voice bank) needs the two sections after BKHD
            at = next(i for i, (tag, _) in enumerate(self.sections) if tag == b"BKHD") + 1
            self.sections[at:at] = [[b"DIDX", b""], [b"DATA", b""]]
        base = self.data_start()
        for obj in self.objects:
            if obj[0] == 2 and struct.unpack_from("<I", obj[2], 4)[0] == 0:
                src = struct.unpack_from("<I", obj[2], 8)[0]
                if src in self.media:
                    o, blob = self.media[src]
                    obj[2] = obj[2][:12] + struct.pack("<III", self.bank_id, base + o, len(blob)) + obj[2][24:]

    def merge(self, other: "Bank") -> dict:
        """Append `other`'s media and HIRC objects (skipping ids already present); returns counts."""
        added_media = added_objs = skipped = 0
        for sid, (_, blob) in other.media.items():
            if sid not in self.media:
                self.media[sid] = (0, blob)
                added_media += 1
        have = {oid for _, oid, _ in self.objects}
        for t, oid, body in other.objects:
            if oid in have:
                skipped += 1
                continue
            self.objects.append([t, oid, bytes(body)])
            have.add(oid)
            added_objs += 1
        self.relayout_media()
        return {"media": added_media, "objects": added_objs, "skipped": skipped}

    def subtree(self, roots) -> set[int]:
        """Object ids reachable from `roots` (events -> actions -> nodes -> children), by scanning bodies for known ids."""
        known = {oid for _, oid, _ in self.objects}
        by_id = {oid: body for _, oid, body in self.objects}
        seen = set()
        stack = [r for r in roots if r in known]
        while stack:
            oid = stack.pop()
            if oid in seen:
                continue
            seen.add(oid)
            body = by_id[oid]
            for k in range(0, len(body) - 3):
                v = struct.unpack_from("<I", body, k)[0]
                if v in known and v not in seen and v != oid:
                    stack.append(v)
        return seen

    def merge_subtree(self, other: "Bank", roots) -> dict:
        """Like merge(), but only `other`'s objects reachable from `roots` (plus the media those sounds embed)."""
        keep = other.subtree(roots)
        sub = Bank(other.to_bytes())
        sub.objects = [o for o in sub.objects if o[1] in keep]
        need = {s[3] for s in sub.sounds() if s[2] == 0}
        sub.media = OrderedDict((sid, v) for sid, v in sub.media.items() if sid in need)
        return self.merge(sub)

    def remap_u32(self, mapping: dict[int, int], expect: dict[int, int] | None = None) -> dict[int, int]:
        """Replace u32 values inside HIRC object bodies (used for bus ids); returns per-id replacement counts."""
        counts = {k: 0 for k in mapping}
        for obj in self.objects:
            body = bytearray(obj[2])
            for k in range(0, len(body) - 3):
                v = struct.unpack_from("<I", body, k)[0]
                if v in mapping:
                    struct.pack_into("<I", body, k, mapping[v])
                    counts[v] += 1
            obj[2] = bytes(body)
        if expect:
            for k, n in expect.items():
                assert counts.get(k, 0) == n, f"bus {k}: expected {n} replacements, made {counts.get(k, 0)}"
        return counts

    def set_mixer_route(self, oid: int, bus: int, volume: float | None = None) -> bool:
        """Point an actor-mixer's (or container's) override bus at `bus` (and set its existing Volume property); False
        when the bank has no such node. Raises if a volume is asked for and the node carries none."""
        for obj in self.objects:
            if obj[1] != oid:
                continue
            assert obj[0] in HIRC_ROUTABLE, f"{oid:#x} is type {obj[0]}, not an actor-mixer or container"
            body = bytearray(obj[2])
            p = 1
            nfx = body[p]
            p += 1
            if nfx:
                p += 1 + nfx * 7
            struct.pack_into("<I", body, p, bus)
            if volume is not None:
                p += 8 + 2
                n = body[p]
                ids = list(body[p + 1:p + 1 + n])
                if PROP_VOLUME not in ids:
                    raise ValueError(f"{oid:#x} has no Volume property to set")
                struct.pack_into("<f", body, p + 1 + n + 4 * ids.index(PROP_VOLUME), volume)
            obj[2] = bytes(body)
            return True
        return False

    def apply_jack_voice_routes(self) -> list[int]:
        """JACK_VOICE_ROUTES on a Jack voice bank (TPS's Quince voice bank of any language, or ours): the actor-mixers
        it found and set."""
        done = []
        for oid, (bus, volume) in JACK_VOICE_ROUTES.items():
            if self.set_mixer_route(oid, bus, volume):
                done.append(oid)
        for oid in JACK_CALLOUT_CONTAINERS:
            if self.set_mixer_route(oid, CALLOUTS_VOICE_BUS):
                done.append(oid)
        return done

    def referenced_ids(self) -> set[int]:
        """Every u32 inside the object bodies (superset of the real cross references)."""
        out = set()
        for _, _, body in self.objects:
            for k in range(0, len(body) - 3):
                out.add(struct.unpack_from("<I", body, k)[0])
        return out

    #; serialisation ------------------------------------------------------------
    def to_bytes(self) -> bytes:
        out = bytearray()
        for tag, payload in self.sections:
            if tag == b"DIDX":
                payload = b"".join(struct.pack("<III", sid, off, len(blob)) for sid, (off, blob) in self.media.items())
            elif tag == b"DATA":
                end = max((off + len(blob) for off, blob in self.media.values()), default=0)
                # untouched banks keep their original DATA length (trailing padding included)
                buf = bytearray(max(end, self._data_len or 0))
                for off, blob in self.media.values():
                    buf[off:off + len(blob)] = blob
                payload = bytes(buf)
            elif tag == b"HIRC":
                payload = struct.pack("<I", len(self.objects)) + b"".join(
                    bytes([t]) + struct.pack("<II", len(body) + 4, oid) + body for t, oid, body in self.objects)
            elif tag == b"STID":
                payload = struct.pack("<II", self.stid_type, len(self.stid)) + b"".join(
                    struct.pack("<I", bid) + bytes([len(name)]) + name.encode("latin1") for bid, name in self.stid.items())
            out += tag + struct.pack("<I", len(payload)) + payload
        return bytes(out)


# ------------------------------------------------------------------------------- packages
class Pck:
    def __init__(self, data: bytes | None = None):
        self.version = 1
        self.langmap_raw = b""
        self.langs: dict[int, str] = {}
        self.banks: list[list] = []      # [id, langId, bytes]
        self.sounds: list[list] = []     # [id, langId, bytes]
        if data is not None:
            self._parse(data)

    def _parse(self, b: bytes) -> None:
        magic, hdr, ver, langsz, bnksz, sndsz, extsz = struct.unpack_from("<4sIIIIII", b, 0)
        assert magic == b"AKPK", "not an AKPK file"
        assert hdr + 8 == 28 + langsz + bnksz + sndsz + extsz, "header size mismatch"
        self.version = ver
        p = 28
        self.langmap_raw = b[p:p + langsz]
        nl = struct.unpack_from("<I", b, p)[0]
        for i in range(nl):
            off, lid = struct.unpack_from("<II", b, p + 4 + 8 * i)
            raw = b[p + off:p + off + 200]
            self.langs[lid] = raw.decode("utf-16-le", "ignore").split("\x00", 1)[0]
        p += langsz

        def table(pos):
            n = struct.unpack_from("<I", b, pos)[0]
            out = []
            for k in range(n):
                fid, blk, fsize, start, lang = struct.unpack_from("<IIIII", b, pos + 4 + 20 * k)
                assert blk == 1, f"unexpected block size {blk}"
                out.append([fid, lang, b[start * blk:start * blk + fsize]])
            return out

        self.banks = table(p)
        p += bnksz
        self.sounds = table(p)
        p += sndsz
        assert b[p:p + extsz] == b"\x00" * 4, "externals table not empty"

    def to_bytes(self) -> bytes:
        banks = sorted(self.banks, key=lambda e: e[0])
        sounds = sorted(self.sounds, key=lambda e: e[0])
        langsz = len(self.langmap_raw)
        bnksz = 4 + 20 * len(banks)
        sndsz = 4 + 20 * len(sounds)
        extsz = 4
        hdr = 20 + langsz + bnksz + sndsz + extsz
        out = bytearray(struct.pack("<4sIIIIII", b"AKPK", hdr, self.version, langsz, bnksz, sndsz, extsz))
        out += self.langmap_raw
        pos = hdr + 8
        entries = []
        for fid, lang, blob in banks + sounds:
            entries.append((fid, 1, len(blob), pos, lang))
            pos += len(blob)
        out += struct.pack("<I", len(banks)) + b"".join(struct.pack("<IIIII", *e) for e in entries[:len(banks)])
        out += struct.pack("<I", len(sounds)) + b"".join(struct.pack("<IIIII", *e) for e in entries[len(banks):])
        out += b"\x00" * 4
        for _, _, blob in banks + sounds:
            out += blob
        return bytes(out)

    def bank(self, bid: int) -> bytes:
        return next(e[2] for e in self.banks if e[0] == bid)

    def set_bank(self, bid: int, lang: int, blob: bytes) -> None:
        for e in self.banks:
            if e[0] == bid:
                e[1], e[2] = lang, blob
                return
        self.banks.append([bid, lang, blob])

    def sound_ids(self) -> set[int]:
        return {e[0] for e in self.sounds}

    def add_sound(self, fid: int, lang: int, blob: bytes) -> bool:
        if fid in self.sound_ids():
            return False
        self.sounds.append([fid, lang, blob])
        return True


# ------------------------------------------------------------------------------- cli
def _info(path):
    data = open(path, "rb").read()
    if data[:4] == b"AKPK":
        pck = Pck(data)
        print(f"{os.path.basename(path)}: langs {pck.langs} banks {len(pck.banks)} streamed {len(pck.sounds)} "
              f"({sum(len(e[2]) for e in pck.sounds) / 1e6:.1f} MB)")
        for bid, lang, blob in pck.banks:
            bk = Bank(blob)
            kinds = {}
            for t, _, _ in bk.objects:
                kinds[HIRC_TYPES.get(t, t)] = kinds.get(HIRC_TYPES.get(t, t), 0) + 1
            print(f"   bank {bid} {bk.name!r} [{pck.langs.get(lang, lang)}] {len(blob)} B media {len(bk.media)} objects {kinds}; problems {bk.validate()[:3]}")
    else:
        bk = Bank(data)
        print(f"{os.path.basename(path)}: bank {bk.bank_id} {bk.name!r} version {bk.version} sections {[s[0] for s in bk.sections]} "
              f"media {len(bk.media)} objects {len(bk.objects)} problems {bk.validate()[:5]}")


def _roundtrip(paths):
    ok = True
    for path in paths:
        data = open(path, "rb").read()
        pck = Pck(data)
        same = pck.to_bytes() == data
        bank_same = all(Bank(blob).to_bytes() == blob for _, _, blob in pck.banks)
        problems = [p for _, _, blob in pck.banks for p in Bank(blob).validate()]
        print(f"{'OK ' if same and bank_same and not problems else 'BAD'} {path}: pck identical {same}, banks identical {bank_same}, problems {problems[:3]}")
        ok = ok and same and bank_same and not problems
    return ok


if __name__ == "__main__":
    if sys.argv[1] == "roundtrip":
        sys.exit(0 if _roundtrip(sys.argv[2:]) else 1)
    elif sys.argv[1] == "info":
        for p in sys.argv[2:]:
            _info(p)
