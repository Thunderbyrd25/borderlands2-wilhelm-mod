"""
Wilhelm in the game's other languages (0.9.2; the Jack mod's ensure_voice_mirrors and its Localization copies), built
on the player's PC from their own Pre-Sequel files at import, after the release's English files.

Voice. The engine takes a package's _Voice bank from Audio\\<language>\\Audio_Banks_<DLCName>.pck, <language> being the
Wwise folder of the game's Language= (WillowEngine.ini [Wwise]: English(US), French(France), German, Italian,
Japanese, Spanish(Spain)). TPS keeps his voice in WillowGame/CookedPCConsole/Audio/<language>/ (Steam installs only
the languages the player picked). His voice bank has the same objects in every language, only the streamed media ids
under them differ (the Jack mod, measured on Quince's), so each language's pack is made the way tools/wilhelm_audio.py
makes the English one, step for step: TPS-only buses re-parented (the recipe's table), renamed GD_Wilhelm_SF_Voice, his
voice root at a BL2 character's level (voice_level), his skill quotes on the Player Callouts sub-bus (callout_routes),
and the HIRC isolation from BL2's ids (wilhelm_audio.isolate: what no event reaches dropped, the objects that share a
BL2 id with other content renumbered: the recipe records the English run's renumbering, as BL2's banks are not read
here). The streamed lines come from that language's streaming pack (the SFX pack for the few that live there), read
entry by entry (the English pack is 537 MB). tools/delta_make.py checks this code against the English(US) pair the
release builds: it must come out byte for byte the same.
A BL2 language folder with no TPS voice on this PC gets the English pair with its language map renamed (the engine
looks the bank up under the current language's name; a byte copy that still says 'english(us)' is silent).

Text. His skill names and descriptions are TPS's objects under their TPS paths (GD_Enforcer_Skills.*), so the
engine localizes them from GD_Enforcer_Skills.<LANG>: TPS's own file of that language is copied (TPS's [useful]
markup turned into BL2's [skill], as for the English text) into DLC/Wilhelm/Compat/Localization/<LANG>, which the DLC
bundle lists (audio.content_files). Our own strings (the roster card, the class mods, the skills reworded for BL2,
which the mod sets at runtime) stay English. A language TPS does not have here is skipped: those players see English.

Nothing here is in the manifest: these files depend on which languages the player installed, so they are checked by
a stamp of their inputs (sizes and mtimes) and rebuilt when one changes; `enforcer setup remove` deletes them with the
rest of DLC/Wilhelm.
"""
import hashlib
import json
import os
import struct

try:
    from .wwise_bank_tool import Bank, Pck, fnv1_32
except ImportError:                                   # tools import this as a plain module
    from wwise_bank_tool import Bank, Pck, fnv1_32

TPS_AUDIO = ("WillowGame", "CookedPCConsole", "Audio")
TPS_LOC = ("WillowGame", "Localization")
DLC_NAME = "wilhelm"
OUR_FILE = "GD_Wilhelm_SF"
TPS_FILE = "GD_Enforcer_Streaming_SF"
VOICE_LANG = "English(US)"
LANGUAGES = ("English(US)", "French(France)", "German", "Italian", "Japanese", "Spanish(Spain)")
VOICE_FILES = (f"Audio_Banks_{DLC_NAME}.pck", f"Audio_Streaming_{DLC_NAME}.pck")
VOICE_STAMP = "enforcer_voice.json"
LOC_PACKAGES = ("GD_Enforcer_Skills",)
LOC_STAMP = "enforcer_text.json"
MARKUP = (("[useful]", "[skill]"), ("[-useful]", "[-skill]"))       # tools/wilhelm_skills.MARKUP

# His voice at a BL2 player character's level (tools/wilhelm_audio.py has the measurement): the Volume -4 on his voice
# root actor-mixer goes to 0, the buses stay.
VOICE_ROOT = 0x2CA98BDD
VOICE_ROOT_BUS = 0x2BF5AA34
VOICE_ROOT_VOLUME = (-4.0, 0.0)     # TPS's value (checked, so a different source is noticed) -> ours
CALLOUTS_BUS = 0x1BB66A97
# his skill quotes: one switch container per event, sent to the callouts sub-bus (wilhelm_audio.py, 2026-10-12)
CALLOUT_CONTAINERS = {
    0x009ECE2D: "GEN_React_Askill_Generic", 0x2AB08889: "GEN_React_Askill_Double",
    0x16CB5733: "GEN_React_Askill_Gladiator", 0x1188AE25: "GEN_React_Askill_Lawbringer",
    0x1804C50D: "GEN_React_Askill_Prototype", 0x30CEB8AA: "GEN_React_VCannon_Activate",
    0x0323FE40: "GEN_React_TProtocols_Start", 0x3C583547: "GEN_React_TProtocols_End",
    0x082B4346: "GEN_React_Inspired", 0x1B1DD67D: "PL_Upgrade",
}


class VoiceError(ValueError):
    pass


def voice_level(bank: Bank) -> float:
    """VOICE_ROOT_VOLUME on his voice bank's root actor-mixer; returns the volume it had. Raises when the mixer, its
    bus or its volume is not TPS's (re-measure before changing anything)."""
    t, body = next(((t, b) for t, oid, b in bank.objects if oid == VOICE_ROOT), (None, None))
    if t != 7:
        raise VoiceError(f"voice bank: actor-mixer {VOICE_ROOT:#x} missing (type {t})")
    p = 1
    nfx = body[p]
    p += 1 + (1 + nfx * 7 if nfx else 0)
    bus = struct.unpack_from("<I", body, p)[0]
    p += 8 + 2
    n = body[p]
    ids = list(body[p + 1:p + 1 + n])
    if bus != VOICE_ROOT_BUS or 0 not in ids:
        raise VoiceError(f"voice bank: {VOICE_ROOT:#x} sends to {bus:#x} with props {ids}; expected bus "
                         f"{VOICE_ROOT_BUS:#x} and a Volume")
    old = struct.unpack_from("<f", body, p + 1 + n + 4 * ids.index(0))[0]
    if abs(old - VOICE_ROOT_VOLUME[0]) > 1e-3 and abs(old - VOICE_ROOT_VOLUME[1]) > 1e-3:
        raise VoiceError(f"voice bank: {VOICE_ROOT:#x} Volume is {old:.2f}, expected {VOICE_ROOT_VOLUME[0]}")
    if not bank.set_mixer_route(VOICE_ROOT, VOICE_ROOT_BUS, VOICE_ROOT_VOLUME[1]):
        raise VoiceError(f"voice bank: {VOICE_ROOT:#x} not set")
    return old


def callout_routes(bank: Bank) -> int:
    """CALLOUT_CONTAINERS -> CALLOUTS_BUS on his voice bank; returns how many. Raises when a container is missing, is not
    a direct child of the voice root, or already sends somewhere else (re-map the events before changing anything)."""
    nodes = {oid: (t, body) for t, oid, body in bank.objects}
    events = {fnv1_32("Play_VOBD_Cork_Enforcer_" + n) for n in CALLOUT_CONTAINERS.values()}
    missing = events - set(nodes)
    if missing:
        raise VoiceError(f"voice bank: events {sorted(hex(e) for e in missing)} missing")
    for oid, name in CALLOUT_CONTAINERS.items():
        t, body = nodes.get(oid, (None, None))
        if t not in (5, 6, 9):
            raise VoiceError(f"voice bank: {name} container {oid:#x} missing (type {t})")
        p = 1
        nfx = body[p]
        p += 1 + (1 + nfx * 7 if nfx else 0)
        bus, parent = struct.unpack_from("<II", body, p)
        if parent != VOICE_ROOT or bus not in (0, CALLOUTS_BUS):
            raise VoiceError(f"voice bank: {name} {oid:#x} has parent {parent:#x} bus {bus:#x}; expected the voice "
                             f"root, no bus")
        ev = nodes[fnv1_32("Play_VOBD_Cork_Enforcer_" + name)][1]
        targets = {struct.unpack_from("<I", nodes[a][1], 2)[0] for a in
                   (struct.unpack_from("<I", ev, 4 + 4 * k)[0] for k in range(struct.unpack_from("<I", ev, 0)[0]))
                   if a in nodes}
        if oid not in targets:
            raise VoiceError(f"voice bank: event {name} does not play {oid:#x}")
        if not bank.set_mixer_route(oid, CALLOUTS_BUS):
            raise VoiceError(f"voice bank: {oid:#x} not set")
    return len(CALLOUT_CONTAINERS)


def shape(bank: Bank) -> str:
    """sha1 over (type, id) of every object and the in-bank media count: what is the same in every language."""
    text = ",".join(f"{t}:{oid:08x}" for t, oid, _ in bank.objects) + f";{len(bank.media)}"
    return hashlib.sha1(text.encode("ascii")).hexdigest()


def isolate_by_recipe(bank: Bank, renumber: dict) -> None:
    """wilhelm_audio.isolate's edits with its English decisions: what no event reaches dropped (with its media), the
    recorded ids renumbered, the media laid out again."""
    events = [oid for t, oid, _ in bank.objects if t == 4]
    keep = bank.subtree(events)
    bank.objects = [o for o in bank.objects if o[1] in keep]
    need = {s[3] for s in bank.sounds() if s[2] == 0}
    for sid in [sid for sid in bank.media if sid not in need]:
        del bank.media[sid]
    mapping = {oid: new for oid, new in renumber.items() if any(o[1] == oid for o in bank.objects) or oid in bank.media}
    if mapping:
        bank.remap_u32(mapping)
        for obj in bank.objects:
            if obj[1] in mapping:
                obj[1] = mapping[obj[1]]
        bank.media = type(bank.media)((mapping.get(sid, sid), v) for sid, v in bank.media.items())
    bank.relayout_media()


def port_voice(blob: bytes, recipe: dict) -> Bank:
    """TPS's GD_Enforcer_Streaming_SF_Voice of any language -> ours (tools/wilhelm_audio.py's steps)."""
    bank = Bank(blob)
    bank.remap_u32({int(k): v for k, v in recipe["remap"].items()})
    bank.rename(OUR_FILE + "_Voice")
    problems = bank.validate()
    if problems:
        raise VoiceError(f"voice bank does not validate: {problems[:2]}")
    voice_level(bank)
    callout_routes(bank)
    isolate_by_recipe(bank, {int(k): v for k, v in recipe["renumber"].items()})
    problems = bank.validate()
    if problems:
        raise VoiceError(f"voice bank does not validate after the edits: {problems[:2]}")
    if recipe.get("shape") and shape(bank) != recipe["shape"]:
        raise VoiceError("this language's voice bank does not have the English bank's objects")
    return bank


# --- the player's files ----------------------------------------------------------------------------------------------
def ci_path(root: str, *parts: str) -> str | None:
    """root/parts as on disk, matching each name without regard to case (a Linux install seen through Wine is usually
    case-insensitive, but not always), or None."""
    if not root:
        return None
    p = os.path.join(root, *parts)
    if os.path.exists(p):
        return p
    cur = root
    for part in parts:
        try:
            names = os.listdir(cur)
        except OSError:
            return None
        low = part.lower()
        hit = next((n for n in names if n.lower() == low), None)
        if hit is None:
            return None
        cur = os.path.join(cur, hit)
    return cur


class LazyPck:
    """A Wwise file package's tables only; entries read on demand (the English streaming pack is 537 MB)."""

    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as fh:
            head = fh.read(28)
            magic, hdr, ver, langsz, bnksz, sndsz, extsz = struct.unpack_from("<4sIIIIII", head, 0)
            if magic != b"AKPK" or hdr + 8 != 28 + langsz + bnksz + sndsz + extsz:
                raise VoiceError(f"{os.path.basename(path)}: not a Wwise file package")
            self.version = ver
            self.langmap_raw = fh.read(langsz)
            tables = fh.read(bnksz + sndsz)
        self.banks, self.sounds = {}, {}
        for base, into in ((0, self.banks), (bnksz, self.sounds)):
            n = struct.unpack_from("<I", tables, base)[0]
            for k in range(n):
                fid, blk, fsize, start, lang = struct.unpack_from("<IIIII", tables, base + 4 + 20 * k)
                into[fid] = (start * blk, fsize, lang)

    def read(self, entry) -> bytes:
        off, size, _lang = entry
        with open(self.path, "rb") as fh:
            fh.seek(off)
            data = fh.read(size)
        if len(data) != size:
            raise VoiceError(f"{os.path.basename(self.path)}: entry at {off} is cut short")
        return data

    def read_many(self, entries: list) -> list:
        out = []
        with open(self.path, "rb") as fh:
            for off, size, _lang in entries:
                fh.seek(off)
                data = fh.read(size)
                if len(data) != size:
                    raise VoiceError(f"{os.path.basename(self.path)}: entry at {off} is cut short")
                out.append(data)
        return out


def langmap(names: dict) -> bytes:
    """A Wwise file-package language map (the Jack mod's _langmap): count, (offset, id) per name sorted by name, the
    names as null-terminated UTF-16LE, padded to 4 bytes; the layout of BL2's own per-language packs."""
    items = sorted(names.items(), key=lambda kv: kv[1])
    strings = b""
    entries = []
    base = 4 + 8 * len(items)
    for lid, name in items:
        entries.append(struct.pack("<II", base + len(strings), lid))
        strings += name.encode("utf-16-le") + b"\x00\x00"
    raw = struct.pack("<I", len(items)) + b"".join(entries) + strings
    return raw + b"\x00" * (-len(raw) % 4)


def tps_voice_files(tps_root: str | None, lang: str) -> tuple:
    """(bank pack, streaming pack, SFX streaming pack) of TPS's voice for `lang`, or (None, None, None)."""
    bank = ci_path(tps_root, *TPS_AUDIO, lang, "Audio_Banks.pck")
    stream = ci_path(tps_root, *TPS_AUDIO, lang, "Audio_Streaming.pck")
    if not bank or not stream:
        return None, None, None
    return bank, stream, ci_path(tps_root, *TPS_AUDIO, "Audio_Streaming.pck")


def tps_voice_languages(tps_root: str | None) -> list:
    return [lang for lang in LANGUAGES if tps_voice_files(tps_root, lang)[0]]


def build_voice(tps_root: str, lang: str, recipe: dict) -> tuple:
    """(banks pack bytes, streaming pack bytes, note) of his voice in `lang` from the player's TPS files."""
    bank_src, stream_src, sfx_src = tps_voice_files(tps_root, lang)
    if not bank_src:
        raise VoiceError(f"no TPS voice files for {lang}")
    lp = LazyPck(bank_src)
    bid = fnv1_32(TPS_FILE + "_Voice")
    if bid not in lp.banks:
        raise VoiceError(f"TPS's {lang} pack has no {TPS_FILE}_Voice")
    voice = port_voice(lp.read(lp.banks[bid]), recipe)
    want = WWISE_LANGUAGE_IDS.get(lang)
    if want is not None and bank_language(voice.to_bytes()) != want:
        raise VoiceError(f"TPS's {lang} voice bank says language {bank_language(voice.to_bytes())}, not {want}")
    out_bank = Pck()
    out_bank.version, out_bank.langmap_raw = lp.version, lp.langmap_raw
    out_bank.banks = [[voice.bank_id, lp.banks[bid][2], voice.to_bytes()]]
    need = voice.streamed_file_ids()
    lstream = LazyPck(stream_src)
    have = {fid: (lstream, e) for fid, e in lstream.sounds.items()}
    if sfx_src:
        for fid, e in LazyPck(sfx_src).sounds.items():
            have.setdefault(fid, (None, e))
    sfx = LazyPck(sfx_src) if sfx_src else None
    out_stream = Pck()
    out_stream.version, out_stream.langmap_raw = lstream.version, lstream.langmap_raw
    picks = sorted(need & set(have))
    for pk in (lstream, sfx):
        if pk is None:
            continue
        mine = [fid for fid in picks if (have[fid][0] is lstream) == (pk is lstream)]
        for fid, blob in zip(mine, pk.read_many([have[fid][1] for fid in mine])):
            out_stream.sounds.append([fid, have[fid][1][2], blob])
    missing = len(need) - len(picks)
    note = f"{len(picks)} of {len(need)} lines from the Pre-Sequel's {lang} files" + (
        f" ({missing} not in its packs)" if missing else "")
    return out_bank.to_bytes(), out_stream.to_bytes(), note


# Wwise's language id, which a language-specific bank carries in its header (BKHD +8) beside the pack's language map:
# read from BL2's own Tulip packs (English(US) 12 ... Spanish(Spain) 33; the SFX bank 0). The engine does not play a
# voice bank whose header names another language than the game's: the English pair re-languaged with the map alone
# was mapped, bound and silent in a Japanese game, grunts included (2026-10-13).
WWISE_LANGUAGE_IDS = {"English(US)": 12, "French(France)": 15, "German": 16, "Italian": 21, "Japanese": 22,
                      "Spanish(Spain)": 33}


def bank_language(blob: bytes) -> int | None:
    """The Wwise language id in a bank's header (None: not a bank)."""
    if blob[:4] != b"BKHD" or len(blob) < 20:
        return None
    return struct.unpack_from("<I", blob, 16)[0]


def set_bank_language(blob: bytes, lang_id: int) -> bytes:
    if blob[:4] != b"BKHD":
        raise VoiceError("not a bank (no BKHD first)")
    return blob[:16] + struct.pack("<I", lang_id) + blob[20:]


def language_id(lang: str, game_root: str | None = None) -> int:
    """Wwise's id of `lang`: the table, else the header of BL2's own Tulip voice bank of that language."""
    if lang in WWISE_LANGUAGE_IDS:
        return WWISE_LANGUAGE_IDS[lang]
    p = os.path.join(game_root or "", "DLC", "Tulip", "Compat", "Audio", lang, "Audio_Banks_tulip.pck")
    try:
        with open(p, "rb") as fh:
            got = bank_language(Pck(fh.read()).banks[0][2])
    except (OSError, IndexError, AssertionError, struct.error):
        got = None
    if not got:
        raise VoiceError(f"no Wwise language id known for {lang}")
    return got


def english_relanguaged(audio_dir: str, lang: str, game_root: str | None = None) -> tuple:
    """(banks, streaming) bytes: our English pair with its language map renamed to `lang` and its voice bank's
    header language set to `lang`'s id."""
    out = []
    lid = language_id(lang, game_root)
    for name in VOICE_FILES:
        with open(os.path.join(audio_dir, VOICE_LANG, name), "rb") as fh:
            pck = Pck(fh.read())
        pck.langmap_raw = langmap({0: "sfx", 1: lang.lower()})
        pck.banks = [[bid, blang, set_bank_language(blob, lid)] for bid, blang, blob in pck.banks]
        out.append(pck.to_bytes())
    return out[0], out[1]


def bl2_languages(game_root: str) -> list:
    """The Wwise language folders this Borderlands 2 can play in, other than English(US) (Gaige's DLC audio folder, the
    Jack mod's game_languages; the base game's folder when that has none)."""
    for parts in (("DLC", "Tulip", "Compat", "Audio"), ("WillowGame", "CookedPCConsole")):
        d = os.path.join(game_root, *parts)
        try:
            names = sorted(n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n)))
        except OSError:
            continue
        langs = [n for n in names if n in LANGUAGES and n != VOICE_LANG]
        if langs:
            return langs
    return [lang for lang in LANGUAGES if lang != VOICE_LANG]


def _inputs(paths: list) -> dict:
    out = {}
    for p in paths:
        try:
            st = os.stat(p)
            out[p] = [st.st_size, int(st.st_mtime)]
        except OSError:
            out[p] = None
    return out


def _read_json(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _write(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".enforcerbuild"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh)


def ensure_voice(tps_root: str | None, game_root: str, compat_dir: str, recipe: dict, english_sha1: list,
                 log=print) -> list:
    """His voice pair in every other language folder BL2 has: from TPS's files of that language when the player has
    them, else the English pair re-languaged. Returns [(language, "tps" | "english")] of the folders that carry it."""
    audio_dir = os.path.join(compat_dir, "Audio")
    if not all(os.path.isfile(os.path.join(audio_dir, VOICE_LANG, n)) for n in VOICE_FILES):
        return []
    done = []
    for lang in bl2_languages(game_root):
        bank, stream, sfx = tps_voice_files(tps_root, lang)
        source = "tps" if bank else "english"
        want = {"version": 3, "source": source, "english": list(english_sha1),
                "inputs": _inputs([p for p in (bank, stream, sfx) if p])}
        dst = os.path.join(audio_dir, lang)
        stamp = _read_json(os.path.join(dst, VOICE_STAMP))
        if isinstance(stamp, dict) and {k: v for k, v in stamp.items() if k != "got"} == want and \
                all(os.path.isfile(os.path.join(dst, n)) for n in VOICE_FILES):
            done.append((lang, stamp.get("got", source)))
            continue
        try:
            how, got = "", source
            if bank:
                try:
                    b, s, how = build_voice(tps_root, lang, recipe)
                except (VoiceError, OSError, struct.error, AssertionError, KeyError, IndexError) as ex:
                    log(f"voice for {lang}: the Pre-Sequel's files could not be used ({str(ex)[:140]}); English instead")
                    got = "english"
            if got == "english":
                b, s = english_relanguaged(audio_dir, lang, game_root)
                how = "English lines (the Pre-Sequel has no voice files for this language here)"
            for name, data in zip(VOICE_FILES, (b, s)):
                _write(os.path.join(dst, name), data)
            want["got"] = got
            _write_json(os.path.join(dst, VOICE_STAMP), want)
            log(f"voice for {lang}: {how}")
            done.append((lang, got))
        except VoiceError as ex:
            log(f"voice for {lang}: {ex}")
        except OSError as ex:            # the pack of the language being played is held open: the next launch
            log(f"voice for {lang}: not now ({ex.strerror or ex}); it is written at the next launch")
    return done


def localize_text(raw: bytes) -> bytes:
    """A TPS localization file (UTF-16LE with BOM) with TPS's markup turned into BL2's."""
    bom = raw[:2] == b"\xff\xfe"
    text = raw[2 if bom else 0:].decode("utf-16-le")
    for old, new in MARKUP:
        text = text.replace(old, new)
    return (b"\xff\xfe" if bom else b"") + text.encode("utf-16-le")


def tps_text_languages(tps_root: str | None) -> list:
    """[(LANG, [source files])]: TPS's localization folders (not INT) with a file for one of LOC_PACKAGES."""
    loc = ci_path(tps_root, *TPS_LOC)
    if not loc:
        return []
    out = []
    for d in sorted(os.listdir(loc)):
        if d.upper() == "INT" or not os.path.isdir(os.path.join(loc, d)):
            continue
        files = [ci_path(loc, d, f"{pkg}.{d}") for pkg in LOC_PACKAGES]
        files = [f for f in files if f]
        if files:
            out.append((d.upper(), files))
    return out


def ensure_text(tps_root: str | None, compat_dir: str, log=print) -> list:
    """TPS's localization of his skills for every language the player's Pre-Sequel has; returns the languages."""
    loc_dir = os.path.join(compat_dir, "Localization")
    done = []
    for lang, files in tps_text_languages(tps_root):
        want = {"version": 1, "inputs": _inputs(files)}
        dst = os.path.join(loc_dir, lang)
        names = [f"{os.path.basename(f).rsplit('.', 1)[0]}.{lang}" for f in files]
        if _read_json(os.path.join(dst, LOC_STAMP)) == want and all(os.path.isfile(os.path.join(dst, n)) for n in names):
            done.append(lang)
            continue
        try:
            for src, name in zip(files, names):
                with open(src, "rb") as fh:
                    _write(os.path.join(dst, name), localize_text(fh.read()))
            _write_json(os.path.join(dst, LOC_STAMP), want)
            done.append(lang)
        except (OSError, UnicodeDecodeError) as ex:
            log(f"skill text for {lang}: {ex}")
    return done


def localization_files(compat_dir: str) -> list:
    """Localization\\<LANG>\\<file> of ours, for the DLC bundle's file list."""
    out = []
    loc = os.path.join(compat_dir, "Localization")
    try:
        langs = sorted(d for d in os.listdir(loc) if os.path.isdir(os.path.join(loc, d)))
    except OSError:
        return out
    for lang in langs:
        for f in sorted(os.listdir(os.path.join(loc, lang))):
            if os.path.splitext(f)[0] in LOC_PACKAGES:
                out.append(f"Localization\\{lang}\\{f}")
    return out
