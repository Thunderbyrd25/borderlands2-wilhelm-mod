"""
Wilhelm's game files, built on the player's machine from their own Borderlands: The Pre-Sequel (and Borderlands 2) files
(the Jack mod's assets.py). The release carries no TPS content: assets/assets_manifest.json (tools/delta_make.py) lists
every file the dev install has under DLC/Wilhelm/Compat -- his packages, roster art, heads and skins, audio packs (with
the voice-level fix already in their bytes), contver.bin, Config/WillowDlc.ini -- with its size and sha1, and how to make
it: our own file as it is, or a .delta (copy these ranges of those sources, then these bytes of ours), or for
GD_Wilhelm_UI.upk a recipe run on an input blob made the same way (uirecipe.py). Each result is checked against the
manifest's hash before it is written, so it is byte-identical to the developer's tested file or it is not written.

A source is described only by the segments a target reads (a package's compressed chunks, a texture cache's chunks, an
audio pack's entries), each with the sha1 of its bytes on disk: the builder reads, checks and inflates just those, in a
bounded cache, so a 1.5 GB texture cache or TPS's 79 MB Startup never sits in the 32-bit game's memory whole.
A segment whose bytes on disk are not the manifest's is read again through the player's file as it describes itself
(sourceview.py: the same content compressed another way, entries elsewhere, the native Linux Pre-Sequel) and checked
by its decompressed sha1; a file that really is another version is named with its build fields (version_hint).

His voice and skill text in the game's other languages are not manifest files: ensure_languages (languages.py) makes
them from the player's own Pre-Sequel languages, after the English ones.

The module is the builder only. Call shape (for the mod, the console and, next, the no-restart first launch):

    plan(paths=None) -> (up to date, to build)            manifest entries, by the on-disk check
    build(status=None, paths=None, tps_root=None, stop=None, on_needed=None) -> result dict
          any thread; status(line) gets progress lines; result: {"built", "failed", "skipped", "ok", "created", "tps"};
          on_needed(result so far) once the last file the roster needs is done (the cosmetics keep building)
    build_steps(...)                                      the same as a generator: one step per file, for a caller
                                                          that wants to spread the work over ticks
    start_background(on_done=None, status=None, on_needed=None)   build() in a daemon thread, callbacks from it;
                                                          stop_background() asks it to stop after the current file
    needed_ready() -> True | False | None                 the roster's files present and current (None: no manifest,
                                                          a dev install; the caller checks the files itself)
    status_text(), find_tps(), set_tps_path(), remove(kind), finish_removal(), clear_removal(), removal_kind()

Nothing here decides what a newly built file means for this launch: `result["created"]` names the files that did not
exist before, and the caller (setup.py) decides.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import threading
import time
import traceback
import zlib

try:
    from . import languages, pace, sourceview, upkinflate
except ImportError:                                   # dev tools and tests import this as a plain module
    import languages
    import pace
    import sourceview
    import upkinflate

TAG = "[Enforcer] setup:"
MOD_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(MOD_DIR, "assets")
GAME_ROOT = os.path.abspath(os.path.join(MOD_DIR, os.pardir, os.pardir))     # sdk_mods/Enforcer -> the game folder
OUT_ROOT = GAME_ROOT                                  # where built files go (configure() redirects it for a test)
DLC_REL = "DLC/Wilhelm"                               # everything we build is below this folder
MANIFEST = os.path.join(ASSETS_DIR, "assets_manifest.json")
TPS_PATH_FILE = os.path.join(ASSETS_DIR, "tps_path.txt")
FINGERPRINT_NAME = "enforcer_fingerprint.txt.gz"   # in sdk_mods, beside the diag log the player sends
LINUX_ENGINE = 2630063                                # the native Linux port's engine build (a Steam Deck log, 2026-10-14)
REMOVED_MARKER = os.path.join(ASSETS_DIR, "removed.txt")
STATE_NAME = "enforcer_build.json"                    # in DLC/Wilhelm: {path: [size, mtime_ns, sha1]} of what we wrote
TPS_MARKER = os.path.join("WillowGame", "CookedPCConsole", "GD_Enforcer_Streaming_SF.upk")
BL2_MARKER = os.path.join("Binaries", "Win32", "Borderlands2.exe")
MAGIC = b"EFD1"
CACHE_BUDGET = 192 << 20                              # inflated segments kept between reads

_manifest = None
_lock = threading.Lock()
_thread = None
_progress = {"phase": "idle", "done": 0, "total": 0, "current": "", "bytes": 0, "bytes_total": 0, "needed_bytes": 0,
             "needed_total": 0, "units": 0.0, "units_total": 0.0, "units_done": 0.0, "cur_u0": 0.0, "cur_expect": 0.0,
             "cur_needed": False, "recipe_c0": None}
# The progress bar (setup.py's corner message). Its unit is the work itself, so it climbs about evenly in time: bytes
# inflated through the game's pure-Python LZO (the build's cost: GD_Wilhelm_SF inflates 94 MB of TPS chunks for 60 MB
# of output, 2026-10-12 offline), plus a little per byte written, plus the UI package's image recipe counted by its
# checkpoints. What a file will cost is known before it is built: its delta's copy ranges against the manifest's source
# segments (expected_units). Output bytes alone were not even (8% for 6 s, then a rush: the first copies inflate whole
# chunks); worker time against fixed estimates was not either (the same file took 6.1 s and 9.7 s of slices).
OUT_UNIT = 0.02                 # units per byte written
RECIPE_UNITS = 35e6             # the recipe's image work: ~2.3 s of slices at the LZO pace of ~15 MB/s
RECIPE_CHECKS = 7900            # pace checkpoints the recipe passes (7867 measured offline; only scales its share)
_seg_starts = {}


def _segments_lzo(sid: str, off: int, length: int, seen: set) -> int:
    """LZO bytes a read of [off, off + length) of a source inflates (segments not counted before: the cache)."""
    segs = manifest()["sources"][sid]["segments"]
    starts = _seg_starts.get(sid)
    if starts is None:
        starts = _seg_starts[sid] = [sg[0] for sg in segs]
    import bisect
    k = max(0, bisect.bisect_right(starts, off) - 1)
    total = 0
    while k < len(segs) and segs[k][0] < off + length:
        if (sid, k) not in seen:
            seen.add((sid, k))
            voff, vlen, foff, flen, digest, codec, extra = segs[k]
            if codec in ("chunk", "lzo"):
                total += vlen
            elif codec in ("zlib", "copy"):
                total += _segments_lzo(sid, extra[0], extra[1], seen)
        k += 1
    return total


def _delta_lzo(name: str, sids: list, seen: set) -> int:
    with open(os.path.join(ASSETS_DIR, name), "rb") as fh:
        ops = zlib.decompress(fh.read()[4:])
    total, p, n, i = 0, 0, len(ops), 0
    while p < n:
        i += 1
        if not i & 1023:
            pace.checkpoint()
        if ops[p] == 0x4C:
            p += 5 + struct.unpack_from("<I", ops, p + 1)[0]
        else:
            si, off, length = struct.unpack_from("<HQI", ops, p + 1)
            p += 15
            total += _segments_lzo(sids[si], off, length, seen)
    return total


def expected_units(entry: dict, seen: set) -> float:
    """The work a target will take, in progress units (see above); `seen` carries the cache across targets."""
    try:
        if "file" in entry:
            return entry["size"] * OUT_UNIT
        if entry.get("recipe") == "ui":
            inp = entry["input"]
            return _delta_lzo(inp["delta"], inp["sources"], seen) + inp["size"] * OUT_UNIT + RECIPE_UNITS
        return _delta_lzo(entry["delta"], entry["sources"], seen) + entry["size"] * OUT_UNIT
    except (OSError, KeyError, ValueError, zlib.error):
        return entry["size"] * OUT_UNIT


_last = {}                                            # the last build's result
_lines = []                                           # log lines from the build thread, for the game thread
_pending = set()                                      # targets the running build has still to write (game paths)


def configure(game_root: str | None = None, out_root: str | None = None, assets_dir: str | None = None) -> None:
    """Point the builder somewhere else (a test's scratch folder, a build outside the game)."""
    global GAME_ROOT, OUT_ROOT, ASSETS_DIR, MANIFEST, TPS_PATH_FILE, REMOVED_MARKER, _manifest
    if game_root:
        GAME_ROOT = os.path.abspath(game_root)
        OUT_ROOT = GAME_ROOT
    if out_root:
        OUT_ROOT = os.path.abspath(out_root)
    if assets_dir:
        ASSETS_DIR = os.path.abspath(assets_dir)
        MANIFEST = os.path.join(ASSETS_DIR, "assets_manifest.json")
        TPS_PATH_FILE = os.path.join(ASSETS_DIR, "tps_path.txt")
        REMOVED_MARKER = os.path.join(ASSETS_DIR, "removed.txt")
    _manifest = None
    _index["tps_at"] = -1e9


def _say(status, msg: str) -> None:
    with _lock:
        _lines.append(msg)
        del _lines[:-200]
    if status is not None:
        try:
            status(msg)
        except Exception:  # noqa: BLE001  a caller's sink must not stop a build
            pass


def take_lines() -> list:
    """The build's log lines since the last call (for the game thread to print)."""
    with _lock:
        out, _lines[:] = list(_lines), []
    return out


def has_manifest() -> bool:
    return os.path.isfile(MANIFEST)


def manifest() -> dict:
    global _manifest
    if _manifest is None:
        with open(MANIFEST, encoding="utf-8") as fh:
            _manifest = json.load(fh)
    return _manifest


def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            pace.checkpoint()
            h.update(chunk)
    return h.hexdigest()


def sha1_bytes(data) -> str:
    """sha1 in 1 MiB pieces (a paced build's checkpoint between them)."""
    h = hashlib.sha1()
    mv = memoryview(data)
    for k in range(0, len(mv), 1 << 20):
        pace.checkpoint()
        h.update(mv[k:k + (1 << 20)])
    return h.hexdigest()


# --- where TPS is (the Jack mod's lookup) ------------------------------------------------------------------------------
def _is_tps(root: str) -> bool:
    return bool(root) and languages.ci_path(root, *TPS_MARKER.split(os.sep)) is not None


def _tps_under(root: str, depth: int = 2) -> str | None:
    """The TPS folder at `root` or up to `depth` folders below it: a store's record can point at a bundle folder that
    holds the game in a subfolder (the Epic Handsome Collection), and the native Linux version keeps its game files in
    BorderlandsPreSequel/steamassets (a Proton BL2 sees it as Z:/home/<user>/.local/share/Steam/...)."""
    if not root or not os.path.isdir(root):
        return None
    if _is_tps(root):
        return root
    if depth <= 0:
        return None
    linux = languages.ci_path(root, "steamassets")
    if linux and _is_tps(linux):
        return linux
    try:
        subs = [os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)) and not d.startswith(".")]
    except OSError:
        return None
    for sub in subs:
        if "presequel" in sub.lower().replace(" ", "").replace("-", "") and _tps_under(sub, 1):
            return _tps_under(sub, 1)
    for sub in subs:
        found = _tps_under(sub, depth - 1)
        if found:
            return found
    return None


def _unix_to_wine(path: str) -> str:
    """A Linux path from a Steam library file (/home/me/Games) as Wine shows it (Z: is the Linux root)."""
    if os.name == "nt" and path.startswith("/"):
        return "Z:" + path.replace("/", "\\")
    return path


def _linux_steam_roots() -> list:
    """Steam's folders in the Linux homes a Proton / Wine BL2 can see (Z: is the Linux root): the native client,
    ~/.steam, the Flatpak and the Snap."""
    out = []
    home = "Z:\\home"
    if os.name != "nt" or not os.path.isdir(home):
        return out
    try:
        homes = [os.path.join(home, h) for h in os.listdir(home)]
    except OSError:
        return out
    for h in homes + ["Z:\\root"]:
        for rel in (".local/share/Steam", ".steam/steam", ".steam/root", ".var/app/com.valvesoftware.Steam/.local/share/Steam",
                    "snap/steam/common/.local/share/Steam"):
            d = os.path.join(h, *rel.split("/"))
            if os.path.isdir(os.path.join(d, "steamapps")):
                out.append(os.path.normpath(d))
    return out


def _steam_libraries() -> list:
    roots = set()
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"), (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.add(os.path.normpath(winreg.QueryValueEx(k, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    steamapps = os.path.abspath(os.path.join(GAME_ROOT, os.pardir, os.pardir))    # <lib>/steamapps/common/Borderlands 2
    if os.path.basename(steamapps).lower() == "steamapps":
        roots.add(os.path.dirname(steamapps))
    roots.update(_linux_steam_roots())
    libs = set(roots)
    for r in list(roots):
        vdf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            try:
                with open(vdf, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    libs.add(os.path.normpath(_unix_to_wine(m.group(1).replace("\\\\", "\\"))))
            except OSError:
                pass
    return sorted(libs)


def _epic_installs() -> list:
    out = []
    base = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests")
    if not os.path.isdir(base):
        return out
    for f in os.listdir(base):
        if not f.endswith(".item"):
            continue
        try:
            with open(os.path.join(base, f), encoding="utf-8") as fh:
                loc = json.load(fh).get("InstallLocation") or ""
            if loc:
                out.append(loc)
        except (OSError, ValueError):
            continue
    return out


def _gog_installs() -> list:
    out = []
    try:
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for key in (r"SOFTWARE\WOW6432Node\GOG.com\Games", r"SOFTWARE\GOG.com\Games"):
                try:
                    with winreg.OpenKey(hive, key) as games:
                        i = 0
                        while True:
                            try:
                                sub = winreg.EnumKey(games, i)
                            except OSError:
                                break
                            i += 1
                            try:
                                with winreg.OpenKey(games, sub) as g:
                                    for name in ("path", "PATH", "exePath"):
                                        try:
                                            v = winreg.QueryValueEx(g, name)[0]
                                            out.append(v if os.path.isdir(v) else os.path.dirname(v))
                                            break
                                        except OSError:
                                            continue
                            except OSError:
                                continue
                except OSError:
                    continue
    except ImportError:
        pass
    return out


def find_tps() -> str | None:
    """The TPS folder: the saved answer first, then every store's records, then the usual places."""
    cands = []
    try:
        with open(TPS_PATH_FILE, encoding="utf-8") as fh:
            saved = fh.read().strip()
        if saved:
            cands.append(saved)
    except OSError:
        pass
    for lib in _steam_libraries():
        cands.append(os.path.join(lib, "steamapps", "common", "BorderlandsPreSequel"))
    cands += _epic_installs()
    cands += _gog_installs()
    cands.append(os.path.join(os.path.dirname(GAME_ROOT), "BorderlandsPreSequel"))
    for drive in "CDEFGH":
        cands += [rf"{drive}:\Program Files (x86)\Steam\steamapps\common\BorderlandsPreSequel", rf"{drive}:\Program Files\Epic Games\BorderlandsPreSequel",
                  rf"{drive}:\Epic Games\BorderlandsPreSequel", rf"{drive}:\GOG Games\Borderlands The Pre-Sequel",
                  rf"{drive}:\Program Files (x86)\GOG Galaxy\Games\Borderlands The Pre-Sequel"]
    for c in cands:
        pace.checkpoint()
        found = _tps_under(c)
        if found:
            found = os.path.normpath(found)
            # the native Linux files in steamassets, with the Windows ones (Proton forced) in the folder above: the
            # Windows ones, which the release is made from (a saved steamassets path would otherwise keep the old ones)
            parent = os.path.dirname(found)
            if os.path.basename(found).lower() == "steamassets" and _is_tps(parent):
                return parent
            return found
    return None


def set_tps_path(path: str) -> str:
    path = os.path.normpath(path.strip().strip('"'))
    found = _tps_under(path)
    if not found:
        return f"{path} does not look like a Pre-Sequel install ({TPS_MARKER} not found in it or two folders below it)"
    os.makedirs(ASSETS_DIR, exist_ok=True)
    with open(TPS_PATH_FILE, "w", encoding="utf-8") as fh:
        fh.write(os.path.normpath(found) + "\n")
    return f"TPS folder set to {os.path.normpath(found)}"


# --- sources ---------------------------------------------------------------------------------------------------------
class Sources:
    """The player's files the deltas copy from, read segment by segment ([voff, vlen, foff, flen, sha1, codec, extra]),
    each segment's file bytes checked against the manifest before use. A segment whose bytes on disk are not the
    manifest's is read again through the player's own file (sourceview.py: another compression, other offsets, an
    audio entry elsewhere) and used when its decompressed bytes are the manifest's ("vsha1"); what that took is kept in
    `notes`, and a file whose content really differs raises SourceMismatch naming its build (the header fields)."""

    def __init__(self, tps_root: str):
        self.roots = {"tps": tps_root, "bl2": GAME_ROOT}
        self.paths = {}
        self.cache = {}          # (sid, segment index) -> bytes, insertion-ordered for eviction
        self.cached = 0
        self.handles = {}
        self.views = {}          # sid -> sourceview object (or the error that made one impossible)
        self.view_cache = {}     # (path, chunk) -> payload of the player's own chunks
        self.notes = {}          # sid -> set of what the fallback did ("same contents, compressed differently", ...)
        self.mismatched = {}     # sid -> why: a file whose content is not the release's
        self.bad = set()         # (sid, segment index) the fallback could not find
        self.objmaps = {}        # sid -> {object key: (virtual offset, size)} in the player's file (fingerprint.object_list)
        self.verified = set()    # (sid, key) whose bytes in the player's file matched the manifest's sha1

    def close(self) -> None:
        for fh in self.handles.values():
            try:
                fh.close()
            except OSError:
                pass
        for v in self.views.values():
            if hasattr(v, "close"):
                v.close()
        self.handles.clear()
        self.views.clear()
        self.view_cache.clear()
        self.cache.clear()
        self.cached = 0

    def resolve(self, sid: str) -> str | None:
        if sid in self.paths:
            return self.paths[sid]
        entry = manifest()["sources"][sid]
        root = self.roots[entry["store"]]
        found = None
        for rel in entry["paths"]:
            p = languages.ci_path(root, *rel.split("/"))         # exact first, then without regard to case
            if p and os.path.isfile(p):
                found = p
                break
        self.paths[sid] = found
        return found

    def _file_bytes(self, sid: str, off: int, length: int) -> bytes:
        fh = self.handles.get(sid)
        if fh is None:
            fh = self.handles[sid] = open(self.resolve(sid), "rb")
        fh.seek(off)
        return fh.read(length)

    def _segment(self, sid: str, k: int) -> bytes:
        key = (sid, k)
        got = self.cache.get(key)
        if got is not None:
            return got
        voff, vlen, foff, flen, digest, codec, extra = manifest()["sources"][sid]["segments"][k]
        if codec in ("zlib", "copy"):
            inner = self.read(sid, extra[0], extra[1])
            data = zlib.decompress(inner) if codec == "zlib" else inner
        else:
            raw = self._file_bytes(sid, foff, flen)
            if len(raw) != flen or hashlib.sha1(raw).hexdigest() != digest:
                data = self._fallback(sid, k)
            elif codec == "raw":
                data = raw
            elif codec == "chunk":
                data = upkinflate.inflate_chunk(raw, 0)[0]
            elif codec == "lzo":
                data = upkinflate.lzo_decompress(raw, vlen)
            elif codec == "summary":
                data = upkinflate.decompressed_summary(raw, extra[0], extra[1], vlen)
            else:
                raise ValueError(f"{sid}: unknown segment codec {codec}")
        if len(data) != vlen:
            raise SourceMismatch(sid, f"segment {k} is {len(data)} B, expected {vlen}")
        if codec in ("chunk", "lzo"):
            _progress["units"] += vlen              # the progress bar's unit (no lock: one store on the GIL)
        self.cache[key] = data
        self.cached += len(data)
        while self.cached > CACHE_BUDGET and len(self.cache) > 1:
            old = next(iter(self.cache))
            self.cached -= len(self.cache.pop(old))
        return data

    # -- a segment not where (or not how) the manifest says: the player's file as it describes itself ---------------
    def _view(self, sid: str):
        v = self.views.get(sid)
        if v is None:
            kind = manifest()["sources"][sid].get("kind", "package")
            try:
                v = sourceview.PckView(self.resolve(sid)) if kind == "pck" else sourceview.PackageView(self.resolve(sid))
            except (OSError, ValueError, struct.error) as ex:
                v = ex
            self.views[sid] = v
        if isinstance(v, Exception):
            raise SourceMismatch(sid, f"cannot be read ({v})")
        return v

    def _note(self, sid: str, what: str) -> None:
        self.notes.setdefault(sid, set()).add(what)

    def _differs(self, sid: str, where: str):
        src = manifest()["sources"][sid]
        fields = None
        if src.get("kind", "").startswith("package"):
            try:
                fields = self._view(sid).fields
            except SourceMismatch:
                pass
        why = (f"its contents differ from the release's {where}, not only in how it is compressed: this is another "
               f"version of the file" + (f" ({sourceview.describe(fields, src.get('header'))})" if fields else ""))
        self.mismatched[sid] = why
        return SourceMismatch(sid, why, plain=True)

    def _fallback(self, sid: str, k: int) -> bytes:
        """_relocate once per segment: a segment found to differ is not inflated again for the next target."""
        if (sid, k) in self.bad:
            raise SourceMismatch(sid, self.mismatched.get(sid, "not the expected data"), plain=True)
        try:
            return self._relocate(sid, k)
        except SourceMismatch:
            self.bad.add((sid, k))
            raise

    def _relocate(self, sid: str, k: int) -> bytes:
        src = manifest()["sources"][sid]
        voff, vlen, foff, flen, digest, codec, extra = src["segments"][k]
        vsha = (src.get("vsha1") or [None] * len(src["segments"]))[k]
        kind = src.get("kind", "package")
        pace.checkpoint()
        if kind == "pck":
            ids = src.get("ids") or []
            fid = ids[k] if k < len(ids) else None
            data = self._view(sid).read(fid) if fid is not None else None
            if data is not None and len(data) == flen and hashlib.sha1(data).hexdigest() == digest:
                self._note(sid, "its entries sit elsewhere in the pack")
                return data
            raise self._differs(sid, f"(entry {fid:#x})" if fid is not None else f"at {foff}")
        if kind == "tfc":
            data = sourceview.tfc_chunk(self.resolve(sid), foff, flen)
            if data is not None and vsha and len(data) == vlen and hashlib.sha1(data).hexdigest() == vsha:
                self._note(sid, "same contents, compressed differently")
                return data
            raise self._differs(sid, f"at {foff}")
        view = self._view(sid)
        if codec == "summary":
            data = view.virtual_summary(vlen)
            if len(data) == vlen:
                if vsha and hashlib.sha1(data).hexdigest() == vsha:
                    self._note(sid, "same header, compressed differently")
                else:
                    # a field differs (GUID, engine or cooker version): the target may not copy it; its sha1 decides
                    self._note(sid, f"header fields differ ({sourceview.describe(view.fields, src.get('header'))})")
                return data
            raise self._differs(sid, "in its header (another length)")
        if not vsha:
            raise SourceMismatch(sid, f"bytes at {foff} are not the expected data")
        ours = src.get("name_offset")
        shift = (view.name_offset - ours) if ours is not None and view.name_offset is not None else 0
        base, err = None, None
        for at in [voff] + ([voff + shift] if shift and voff >= ours else []):
            try:
                data = view.read(at, vlen, self.view_cache)
            except pace.Stopped:
                raise
            except Exception as ex:  # noqa: BLE001  lzo.error included: a damaged file, or one of another version
                err = f"cannot be read at {at} ({type(ex).__name__}: {ex})"
                continue
            self._trim_view_cache()
            if at == voff:
                base = data
            if hashlib.sha1(data).hexdigest() == vsha:
                self._note(sid, "same contents, compressed differently" + (f", {shift:+d} bytes along" if at != voff else ""))
                return data
        return self._by_objects(sid, k, base, err)

    def _trim_view_cache(self) -> None:
        while len(self.view_cache) > 8:                      # the player's own chunks: a few at a time
            self.view_cache.pop(next(iter(self.view_cache)))

    def _objmap(self, sid: str) -> dict:
        m = self.objmaps.get(sid)
        if m is None:
            try:
                from . import fingerprint
            except ImportError:
                import fingerprint
            m = {key: (off, size) for off, size, key, _cls in fingerprint.object_list(self._view(sid))}
            self.objmaps[sid] = m
        return m

    def _by_objects(self, sid: str, k: int, base, err) -> bytes:
        """Another cook of the same data (2026-11-01, the Epic Handsome Collection: same objects, other block layout,
        regenerated material IDs): the segment's bytes rebuilt from the objects the targets copy (manifest "objects",
        delta_make.py), each found by its path in the player's file and checked whole against the release's sha1. The
        bytes no copy reads stay the player's own (or zeros); the built file's sha1 decides as always."""
        src = manifest()["sources"][sid]
        voff, vlen = src["segments"][k][0], src["segments"][k][1]
        objs = src.get("objects") or []
        if base is None and (err or not objs):
            self.mismatched[sid] = err or f"its bytes at {voff} cannot be read"
            raise SourceMismatch(sid, self.mismatched[sid], plain=True)
        try:
            mine = self._objmap(sid)
        except SourceMismatch:
            raise
        except Exception as ex:  # noqa: BLE001  its tables cannot be read: not the same package
            raise self._differs(sid, f"(its object tables cannot be read: {type(ex).__name__})")
        out = bytearray(base) if base is not None and len(base) == vlen else bytearray(vlen)
        view = self._view(sid)
        lo, hi = 0, len(objs)
        while lo < hi:                                       # the first object ending past voff
            mid = (lo + hi) // 2
            if objs[mid][0] + objs[mid][1] <= voff:
                lo = mid + 1
            else:
                hi = mid
        j = lo
        while j < len(objs) and objs[j][0] < voff + vlen:
            o_off, size, key, sha = objs[j][:4]
            blank = objs[j][4] if len(objs[j]) > 4 else ()
            j += 1
            here = mine.get(key)
            if here is None or here[1] != size:
                raise self._differs(sid, f"(its object {key} is " + ("missing)" if here is None else
                                                                     f"{here[1]} B, the release's {size} B)"))
            self._check_object(sid, key, here, sha, blank)
            a, b = max(voff, o_off), min(voff + vlen, o_off + size)
            out[a - voff:b - voff] = view.read(here[0] + (a - o_off), b - a, self.view_cache)
            self._trim_view_cache()
        self._note(sid, "another cook of the same objects (read by path)")
        return bytes(out)

    def _check_object(self, sid: str, key: str, here: tuple, sha: str, blank=()) -> None:
        """The player's object against the release's sha1; `blank`: [start, end) within it that another cook
        regenerates (a material's IDs and compiled tail, tools/volatile.py), zeros on both sides."""
        if (sid, key) in self.verified:
            return
        view, h = self._view(sid), hashlib.sha1()
        off, size = here
        for p in range(0, size, 1 << 20):
            pace.checkpoint()
            piece = view.read(off + p, min(1 << 20, size - p), self.view_cache)
            self._trim_view_cache()
            if blank:
                piece = bytearray(piece)
                for x, y in blank:
                    x, y = max(x - p, 0), min(y - p, len(piece))
                    if x < y:
                        piece[x:y] = bytes(y - x)
            h.update(piece)
        if h.hexdigest() != sha:
            raise self._differs(sid, f"(its object {key} has other data)")
        self.verified.add((sid, key))

    def read(self, sid: str, off: int, length: int) -> bytes:
        segs = manifest()["sources"][sid]["segments"]
        lo, hi = 0, len(segs) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if segs[mid][0] <= off:
                lo = mid
            else:
                hi = mid - 1
        out = bytearray()
        pos, end, k = off, off + length, lo
        while pos < end:
            if k >= len(segs) or not segs[k][0] <= pos < segs[k][0] + segs[k][1]:
                raise ValueError(f"{sid}: no segment holds offset {pos}")
            pace.checkpoint()
            data = self._segment(sid, k)
            a = pos - segs[k][0]
            take = min(end, segs[k][0] + segs[k][1]) - pos
            out += data[a:a + take]
            pos += take
            k += 1
        return bytes(out)


class SourceMismatch(ValueError):
    def __init__(self, sid: str, why: str, plain: bool = False):
        super().__init__(f"{sid.split(':', 1)[1]}: {why}" + ("" if plain else
                                                           " (your copy differs from the one the release was made with)"))
        self.sid = sid


def apply_delta(name: str, sids: list, sources: Sources) -> bytes:
    with open(os.path.join(ASSETS_DIR, name), "rb") as fh:
        blob = fh.read()
    pace.checkpoint()
    if blob[:4] != MAGIC:
        raise ValueError(f"{name}: not a delta")
    d, ops, rest = zlib.decompressobj(), bytearray(), memoryview(blob)[4:]
    while rest:                                          # in pieces: a paced build's checkpoint between them
        pace.checkpoint()
        ops += d.decompress(rest[:1 << 20])
        rest = rest[1 << 20:]
    ops += d.flush()
    out = bytearray()
    p, n = 0, len(ops)
    while p < n:
        pace.checkpoint()
        kind = ops[p]
        p += 1
        if kind == 0x4C:                                         # 'L': our bytes
            length = struct.unpack_from("<I", ops, p)[0]
            p += 4
            out += ops[p:p + length]
            p += length
            _progress["units"] += length * OUT_UNIT                          # the progress bar (no lock: one store)
        elif kind == 0x43:                                       # 'C': a copy out of a source
            si, off, length = struct.unpack_from("<HQI", ops, p)
            p += 14
            out += sources.read(sids[si], off, length)
            _progress["units"] += length * OUT_UNIT
        else:
            raise ValueError(f"{name}: bad op {kind} at {p - 1}")
    return out


def build_bytes(entry: dict, sources: Sources) -> bytes:
    if "file" in entry:
        with open(os.path.join(ASSETS_DIR, entry["file"]), "rb") as fh:
            return fh.read()
    if entry.get("recipe") == "ui":
        try:
            from . import uirecipe
        except ImportError:
            import uirecipe
        inp = entry["input"]
        blob = bytes(apply_delta(inp["delta"], inp["sources"], sources))
        _progress["recipe_c0"] = pace.stats["checks"]                           # the recipe: by its checkpoints
        if len(blob) != inp["size"] or sha1_bytes(blob) != inp["sha1"]:
            raise ValueError("the UI recipe's input does not match (a source file differs)")
        with open(os.path.join(ASSETS_DIR, entry["recipe_file"]), encoding="utf-8") as fh:
            recipe = json.load(fh)
        return uirecipe.build(blob, recipe)
    return apply_delta(entry["delta"], entry["sources"], sources)


def entry_sources(entry: dict) -> list:
    return list(entry.get("sources", [])) + list(entry.get("input", {}).get("sources", []))


# --- targets and the record of what we wrote ---------------------------------------------------------------------------
def target_path(entry_or_path) -> str:
    rel = entry_or_path["path"] if isinstance(entry_or_path, dict) else entry_or_path
    return os.path.join(OUT_ROOT, *rel.split("/"))


def _state_path() -> str:
    return os.path.join(OUT_ROOT, *DLC_REL.split("/"), STATE_NAME)


def read_state() -> dict:
    """{path: [size, mtime_ns, sha1]} of the files the builder wrote or verified (DLC/Wilhelm/enforcer_build.json)."""
    try:
        with open(_state_path(), encoding="utf-8") as fh:
            return json.load(fh).get("files", {})
    except (OSError, ValueError, AttributeError):
        return {}


def _write_state(files: dict) -> None:
    p = _state_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"version": manifest().get("version"), "files": files}, fh, indent=0)
    os.replace(tmp, p)


def _record(entry: dict, state: dict) -> None:
    st = os.stat(target_path(entry))
    state[entry["path"]] = [st.st_size, st.st_mtime_ns, entry["sha1"]]


def target_ok(entry: dict, state: dict | None = None, record: bool = True) -> bool:
    """The file on disk is the manifest's: by the record when size and mtime still match, else by hash (a match is
    recorded, so the next check is a stat)."""
    p = target_path(entry)
    try:
        st = os.stat(p)
    except OSError:
        return False
    if st.st_size != entry["size"]:
        return False
    state = read_state() if state is None else state
    s = state.get(entry["path"])
    if s and s[0] == st.st_size and s[1] == st.st_mtime_ns and s[2] == entry["sha1"]:
        return True
    if sha1_file(p) != entry["sha1"]:
        return False
    if record:
        _record(entry, state)
        try:
            _write_state(state)
        except OSError:
            pass
    return True


def plan(paths=None) -> tuple:
    """(up to date, to build) manifest target entries; `paths` limits to those manifest paths."""
    state = read_state()
    ok, todo = [], []
    for e in manifest()["targets"]:
        if paths is not None and e["path"] not in paths:
            continue
        (ok if target_ok(e, state, record=False) else todo).append(e)
    return ok, todo


# --- one built file, before the mod loads it (customs.py's heads and skins) ----------------------------------------------
# A package the engine cannot read in full is a fatal "I/O failure operating on '<package>'" dialog, not a Python
# exception (0.9.1, a player wearing CD_Wilhelm_Head_Ma_Enf04: the file was there, so it was loaded). So a file of ours
# is loaded only when it is the manifest's file, size and sha1 (target_ok: a stat once the record has it); never while
# the build has it in hand; and a file that is missing says why (its sources, the last build's result).
DLC_NAMES = {"tps": {"Marigold": "The Claptastic Voyage", "Petunia": "the Holodome Onslaught",
                     "Crocus": "the Lady Hammerlock pack", "Quince": "the Handsome Jack Doppelganger pack"},
             "bl2": {"Tulip": "the Mechromancer pack"}}
STORE_NAMES = {"tps": "the Pre-Sequel", "bl2": "Borderlands 2"}
_index = {"manifest": None, "by_path": {}, "tps": None, "tps_at": -1e9}


def entry_for(rel: str) -> dict | None:
    """The manifest's target entry for a path relative to the game folder ('DLC/Wilhelm/...'), None without one."""
    if not has_manifest():
        return None
    m = manifest()
    if _index["manifest"] is not m:
        _index["manifest"] = m
        _index["by_path"] = {e["path"].lower(): e for e in m["targets"]}
    return _index["by_path"].get(rel.replace("\\", "/").lower())


def _tps_cached() -> str | None:
    """find_tps() at most every 30 s (it reads the registry and probes drives)."""
    if time.monotonic() - _index["tps_at"] > 30.0:
        _index["tps"] = find_tps()
        _index["tps_at"] = time.monotonic()
        _index["present"] = {}
    return _index["tps"]


def missing_sources(entry: dict, tps_root: str | None = None) -> list:
    """The source ids of `entry` that are not on this PC (the Pre-Sequel's and Borderlands 2's own files)."""
    roots = {"tps": tps_root or _tps_cached(), "bl2": GAME_ROOT}
    seen = _index.setdefault("present", {})                 # (root, sid) -> on disk; 85 targets share their sources
    out = []
    for sid in entry_sources(entry):
        src = manifest()["sources"].get(sid, {})
        root = roots.get(src.get("store", sid.split(":", 1)[0]))
        key = (root, sid)
        if key not in seen:
            seen[key] = bool(root) and any(os.path.isfile(languages.ci_path(root, *rel.split("/")) or "")
                                           for rel in src.get("paths", []))
        if not seen[key]:
            out.append(sid)
    return out


def needs_text(sids: list) -> str:
    """'needs the Pre-Sequel's The Claptastic Voyage files (DLC/Marigold)' for missing source ids, grouped by DLC."""
    groups = []
    for sid in sids:
        store, rel = sid.split(":", 1) if ":" in sid else ("tps", sid)
        parts = rel.split("/")
        if parts[0] == "DLC" and len(parts) > 1:
            name = DLC_NAMES.get(store, {}).get(parts[1], parts[1])
            text = f"{STORE_NAMES.get(store, store)}'s {name} files (DLC/{parts[1]})"
        else:
            text = f"{STORE_NAMES.get(store, store)}'s {rel}"
        if text not in groups:
            groups.append(text)
    return "needs " + ", ".join(groups[:3]) + (f" and {len(groups) - 3} more" if len(groups) > 3 else "")


def why_not_built(entry: dict) -> str:
    """Why a target is not on disk: the last build's word for it, else its missing sources, else not built yet."""
    for p, why in _last.get("failed", []):
        if p == entry["path"]:
            return f"its build failed: {why}"
    gone = missing_sources(entry)
    if gone:
        return needs_text(gone)
    for p, why in _last.get("skipped", []):
        if p == entry["path"]:
            return f"not built: {why}"
    if _tps_cached() is None:
        return "not built: the Pre-Sequel was not found (enforcer setup path <folder>)"
    return "not built yet (enforcer setup build)"


def file_state(rel: str, verify: bool = True, state: dict | None = None) -> tuple:
    """(status, why) of one file of ours: "ok", "building" (the running build has it to write), "missing" or
    "damaged" (not the manifest's size or sha1: an interrupted copy, a disk or antivirus fault, an old build).
    verify=False checks presence and size only (cheap, for lists); True also the hash (a stat once recorded). A path
    the manifest does not list (a dev install) is checked for presence and the package magic only."""
    p = target_path(rel)
    if pending(p):
        return "building", "still being built"
    entry = entry_for(rel)
    try:
        st = os.stat(p)
    except OSError:
        return "missing", (why_not_built(entry) if entry is not None else "not installed")
    if entry is None:
        try:
            with open(p, "rb") as fh:
                magic = fh.read(4)
        except OSError as ex:
            return "damaged", f"unreadable ({ex.strerror or ex})"
        return ("ok", "") if magic == b"\xc1\x83\x2a\x9e" else ("damaged", "not a package file")
    if st.st_size != entry["size"]:
        return "damaged", f"{st.st_size} bytes instead of {entry['size']} (a partial or damaged file)"
    if verify:
        try:
            good = target_ok(entry, state, record=not busy())
        except OSError as ex:
            return "damaged", f"unreadable ({ex.strerror or ex})"
        if not good:
            return "damaged", "its contents are not the release's (hash mismatch)"
    return "ok", ""


def needed_ready() -> bool | None:
    """The files his roster entry needs (manifest "needed") are present and current; None without a manifest (a dev
    install: tools/install.py put the files, the caller checks them itself)."""
    if not has_manifest():
        return None
    if removed():
        return False
    state = read_state()
    record = not busy()                 # the build thread owns the record while it runs (one writer)
    return all(target_ok(e, state, record=record) for e in manifest()["targets"] if e.get("needed"))


# --- the other languages (languages.py) -------------------------------------------------------------------------------
def compat_dir() -> str:
    return os.path.join(OUT_ROOT, *DLC_REL.split("/"), "Compat")


def ensure_languages(status=None, tps_root: str | None = None) -> str:
    """His voice in every other language folder BL2 has (TPS's lines of that language when the player has them, else
    English) and TPS's skill text in every language it has, next to the release's English files. Under a second per
    language the first time, a stat per file after (stamped). Returns a one-line summary ("" when nothing applies)."""
    if not has_manifest() or removed():
        return ""
    m = manifest()
    recipe = m.get("voice")
    english = [e for e in m["targets"] if "/Audio/English(US)/" in e["path"]]
    tps = tps_root or find_tps()
    parts = []

    def log(line: str) -> None:
        _say(status, line)
    state = read_state()
    if recipe and english and all(target_ok(e, state, record=not busy()) for e in english):
        done = languages.ensure_voice(tps, GAME_ROOT, compat_dir(), recipe, [e["sha1"] for e in english], log)
        own = [lang for lang, got in done if got == "tps"]
        eng = [lang for lang, got in done if got != "tps"]
        if own:
            parts.append(f"his voice in {', '.join(own)}")
        if eng:
            parts.append(f"English voice for {', '.join(eng)} (the Pre-Sequel has no voice files for them here)")
    if tps:
        text = languages.ensure_text(tps, compat_dir(), log)
        if text:
            parts.append(f"skill text in {', '.join(text)}")
    return "; ".join(parts)


def check_sources(status=None, deep: int = 3) -> list:
    """`enforcer setup check`: every source file the release reads, against the manifest: present, its segments as on
    the developer's disk, or the same content stored another way, or another version (with its header fields beside
    the release's). The first `deep` files that differ on disk are also read through their own tables (inflating)."""
    lines = []

    def say(line: str) -> None:
        lines.append(line)
        _say(status, line)
    if not has_manifest():
        say("no assets manifest (a development install)")
        return lines
    tps = find_tps()
    say(f"Pre-Sequel: {tps or 'not found'}" + (f" ({tps_store(tps) or 'store not known'})" if tps else "")
        + f"; the release was made from build {(manifest().get('tps_build') or {}).get('steam', '?')} (Windows, Steam)")
    sources = Sources(tps)
    counts = {"ok": 0, "missing": 0, "other": 0, "differs": 0}
    engines = set()                                   # the engine builds of the files that differ (the Linux port's)
    try:
        for sid, src in sorted(manifest()["sources"].items()):
            pace.checkpoint()
            path = sources.resolve(sid) if (src["store"] != "tps" or tps) else None
            name = sid.split(":", 1)[1]
            if path is None:
                counts["missing"] += 1
                say(f"missing: {name}")
                continue
            bad = []
            for k, seg in enumerate(src["segments"]):
                voff, vlen, foff, flen, digest, codec, extra = seg
                if codec in ("zlib", "copy"):
                    continue
                raw = sources._file_bytes(sid, foff, flen)
                if len(raw) != flen or hashlib.sha1(raw).hexdigest() != digest:
                    bad.append(k)
            if not bad:
                counts["ok"] += 1
                continue
            head = ""
            if src.get("kind", "").startswith("package"):
                try:
                    head = "; " + sourceview.describe(sources._view(sid).fields, src.get("header"))
                    engines.add((sources._view(sid).fields or {}).get("engine"))
                except SourceMismatch as ex:
                    head = f"; {ex}"
            verdict = f"{len(bad)} of {len(src['segments'])} segments not as on the developer's disk"
            if deep > 0:
                deep -= 1
                try:
                    for k in bad:
                        sources._segment(sid, k)
                    verdict += f"; the same content stored another way ({'; '.join(sorted(sources.notes.get(sid, ())))})"
                    counts["other"] += 1
                except SourceMismatch as ex:
                    verdict += f"; DIFFERENT: {str(ex).split(': ', 1)[-1]}"
                    counts["differs"] += 1
                sources.cache.clear()
                sources.cached = 0
            else:
                counts["differs"] += 1
            say(f"{name}: {verdict}{head}")
    finally:
        sources.close()
    say(f"{counts['ok']} source files as the release expects, {counts['other']} stored another way, "
        f"{counts['differs']} not (or not checked deeply), {counts['missing']} missing"
        + (f". {version_hint(tps, tps_store(tps, engines))}" if counts["differs"] else ""))
    return lines


# --- building ----------------------------------------------------------------------------------------------------------
def _write_file(entry: dict, data: bytes) -> bool:
    """Write atomically; True when the file did not exist before."""
    p = target_path(entry)
    created = not os.path.exists(p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".enforcerbuild"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, p)
    return created


def _drop_bad(entry: dict) -> str:
    """A target this build could not make, still on disk from before: it is not the manifest's file (plan() put it in
    the to-do list), so it goes, and nothing (the engine's by-name lookup included) can read it. Not one the game has
    open (WinError 32): that one stays, and the mod never loads it by path (file_state)."""
    p = target_path(entry)
    if "/CD_Wilhelm_" not in entry["path"] or not os.path.exists(p):
        return ""                 # his heads and skins only: the roster's files have their own gate (needed_ready)
    try:
        os.remove(p)
        return "; the old file there (not the release's) was deleted"
    except OSError as ex:
        return f"; the old file there (not the release's) is kept: {ex.strerror or ex}"


def build_steps(status=None, paths=None, tps_root=None, stop=None, result=None, on_needed=None, all_needed=False):
    """build() one file per step (a generator): yields the result dict after each target. The caller may stop iterating
    at any step; the record is written as files land, so the next call picks up where this one stopped. on_needed(a
    copy of the result) is called once, right after the last target the roster needs (manifest "needed": they come
    first) was built, failed or skipped; never when there was none to build. all_needed: every target counts as one
    the roster needs (on_needed after the last one, the progress over all of them): his heads and skins are built
    before he is offered (2026-10-12: previewing a head not built yet crashed the game)."""
    def _roster(e) -> bool:
        return all_needed or bool(e.get("needed"))
    t0 = time.time()
    result = result if result is not None else {}
    result.update({"built": [], "failed": [], "skipped": [], "ok": [], "created": [], "tps": None, "seconds": 0.0})
    if not has_manifest():
        _say(status, "no assets manifest (a development install): nothing to build")
        result["skipped"].append(("*", "no manifest"))
        yield result
        return
    pace.checkpoint()
    ok, todo = plan(paths)
    pace.checkpoint()
    result["ok"] = [e["path"] for e in ok]
    if not todo:
        _say(status, f"all {len(ok)} files present and current")
        yield result
        return
    tps = tps_root or find_tps()
    pace.checkpoint()
    result["tps"] = tps
    if tps is None:
        _say(status, "Borderlands: The Pre-Sequel was not found; tell the mod where it is: enforcer setup path <folder>")
        result["skipped"] += [(e["path"], "Pre-Sequel not found") for e in todo]
        yield result
        return
    _say(status, f"building {len(todo)} of {len(ok) + len(todo)} files from {tps}")
    needed_left = {e["path"] for e in todo if _roster(e)}
    with _lock:
        _pending.clear()
        _pending.update(os.path.normcase(os.path.abspath(target_path(e))) for e in todo)

    def name_version() -> None:
        # another version of the Pre-Sequel: named, and (unless the native Linux one, whose fix is known) its
        # fingerprint written for the player to send, so nobody has to ask for logs or commands. Once a build: the
        # fingerprint covers every source file, whichever turned out to differ
        if sources.mismatched and "hint" not in result:
            bl2 = sorted(sid.rsplit("/", 1)[-1] for sid in sources.mismatched if sid.startswith("bl2:"))
            if bl2 and len(bl2) == len(sources.mismatched):
                # Borderlands 2's own file (Gaige's Mechromancer pack; 2026-11-02 report: GD_Tulip_Mechro_Streaming_SF
                # read as "another cook" yet the built file missed its hash): the Pre-Sequel is not the cause, and no
                # fingerprint of it would show anything
                result.update(store="bl2", hint=bl2_hint(bl2), fingerprint=None)
                return
            store = tps_store(tps, _mismatch_engines(sources))
            fp = write_fingerprint(tps) if store != "linux" else None
            result.update(store=store, hint=version_hint(tps, store, fp), fingerprint=fp)

    def needed_step(path: str) -> None:
        if path in needed_left:
            needed_left.discard(path)
            if not needed_left and on_needed is not None:
                name_version()                   # before the roster's result goes out: its failure dialog says it
                try:
                    on_needed({k: (list(v) if isinstance(v, list) else v) for k, v in result.items()})
                except Exception:  # noqa: BLE001  a caller's callback must not stop a build
                    _say(status, "on_needed failed: " + traceback.format_exc().splitlines()[-1])
    sources = Sources(tps)
    state = read_state()
    with _lock:
        _progress.update({"phase": "building", "done": 0, "total": len(todo), "current": "", "bytes": 0,
                          "bytes_total": sum(e["size"] for e in todo), "needed_bytes": 0,
                          "needed_n": sum(1 for e in todo if _roster(e)), "needed_done_n": 0,
                          "needed_total": sum(e["size"] for e in todo if _roster(e)),
                          "units": 0.0, "units_done": 0.0, "cur_u0": 0.0, "cur_expect": 0.0, "cur_needed": False,
                          "recipe_c0": None, "units_total": 0.0})
    seen = set()
    expect = {}
    try:
        for e in todo:
            if _roster(e):
                expect[e["path"]] = max(1.0, expected_units(e, seen))
    except pace.Stopped:
        raise
    except Exception:  # noqa: BLE001  the bar only
        pass
    _progress["units_total"] = sum(expect.values())
    try:
        for e in todo:
            if stop is not None and stop.is_set():
                result["skipped"] += [(x["path"], "stopped") for x in todo if x["path"] not in
                                      {p for p in result["built"]} | {p for p, _ in result["failed"]} | {p for p, _ in result["skipped"]}]
                _say(status, "stopped")
                result["stopped"] = True
                break
            with _lock:
                _progress.update(current=e["path"], cur_needed=e["path"] in expect, cur_expect=expect.get(e["path"], 0.0),
                                 cur_u0=_progress["units"], recipe_c0=None)
            gone = [sid for sid in entry_sources(e) if sources.resolve(sid) is None]
            if gone:
                why = needs_text(gone)           # skipped cleanly: a cosmetic is left out, never half-written
                result["skipped"].append((e["path"], why))
                _say(status, f"skipped {e['path']}: {why}" + _drop_bad(e))
            else:
                t1 = time.time()
                try:
                    data = build_bytes(e, sources)
                    if len(data) != e["size"] or sha1_bytes(data) != e["sha1"]:
                        read = [f"{sid.rsplit('/', 1)[-1]}: {'; '.join(sorted(sources.notes[sid]))}"
                                for sid in entry_sources(e) if sid in sources.notes]
                        for sid in entry_sources(e):
                            if any("another cook" in n for n in sources.notes.get(sid, ())):
                                sources.mismatched.setdefault(sid, "read by object, but the built file differs")
                        raise ValueError(f"built {len(data)} B, hash mismatch (a source file differs from the one the "
                                         f"release was made with" + (f"; read another way: {', '.join(read[:3])}" if read
                                                                     else "") + ")")
                    if _write_file(e, data):
                        result["created"].append(e["path"])
                    _record(e, state)
                    _write_state(state)
                    result["built"].append(e["path"])
                    _say(status, f"built {e['path']} ({e['size'] / 1e6:.1f} MB, {time.time() - t1:.1f}s)")
                except pace.Stopped:
                    result["skipped"] += [(x["path"], "stopped") for x in todo[todo.index(e):]]
                    result["stopped"] = True
                    _say(status, "stopped")
                    break
                except Exception as ex:  # noqa: BLE001
                    msg = str(ex) if isinstance(ex, (ValueError, OSError)) else traceback.format_exc().splitlines()[-1]
                    result["failed"].append((e["path"], msg))
                    _say(status, f"FAILED {e['path']}: {msg}" + _drop_bad(e))
            with _lock:
                _progress["done"] += 1
                if _roster(e):
                    _progress["needed_done_n"] += 1
                _progress["bytes"] += e["size"]
                if _roster(e):
                    _progress["needed_bytes"] += e["size"]
                    _progress["units_done"] += expect.get(e["path"], 0.0)
                _progress.update(cur_needed=False, cur_expect=0.0, recipe_c0=None)
            result["seconds"] = time.time() - t0
            with _lock:
                _pending.discard(os.path.normcase(os.path.abspath(target_path(e))))
            needed_step(e["path"])
            yield result
    finally:
        name_version()
        for line in source_report(sources, tps, result.get("hint")):
            _say(status, line)
        sources.close()
        with _lock:
            _progress.update({"phase": "done", "current": ""})
            _pending.clear()
        result["seconds"] = time.time() - t0
        _last.clear()
        _last.update(result)
        _say(status, f"{len(result['built'])} built, {len(result['failed'])} failed, {len(result['skipped'])} skipped "
                     f"in {result['seconds']:.0f}s")


def linux_tps(tps: str | None) -> bool:
    """The native Linux version of the Pre-Sequel (its game files in BorderlandsPreSequel/steamassets)."""
    return bool(tps) and "steamassets" in tps.replace("\\", "/").lower().split("/")


def tps_store(tps: str | None, engines=()) -> str:
    """Which version of the Pre-Sequel `tps` is: "linux" (the native port: its folder, or the engine build of a file
    that differs), "epic", "gog", "steam" or "" (not known)."""
    if not tps:
        return ""
    if linux_tps(tps) or LINUX_ENGINE in engines:
        return "linux"
    here = os.path.normcase(os.path.normpath(tps))
    for up in (tps, os.path.dirname(tps)):             # the Handsome Collection holds the game in a subfolder
        if os.path.isdir(os.path.join(up, ".egstore")):
            return "epic"
    try:
        epic = [os.path.normcase(os.path.normpath(loc)) for loc in _epic_installs()]
        if any(here == loc or here.startswith(loc + os.sep) for loc in epic) or                 "epic games" in here.replace("\\", "/").split("/"):
            return "epic"
        if any(f.lower().startswith("goggame-") for f in os.listdir(tps)):
            return "gog"
    except OSError:
        pass
    return "steam" if "steamapps" in here.replace("\\", "/").split("/") else ""


STORE_NAMES = {"epic": "Your Pre-Sequel is the Epic Games version: its files",
               "gog": "Your Pre-Sequel is the GOG version: its files", "": "Your Pre-Sequel's files"}


def version_hint(tps: str | None, store: str | None = None, fingerprint: str | None = None) -> str:
    """What to do about Pre-Sequel files of another version: the player's version named, with the one step that
    helps (Proton for the native Linux port; otherwise the fingerprint to send, once one was written)."""
    build = (manifest().get("tps_build") or {}).get("steam") if has_manifest() else None
    made = f"the Windows Steam version of the Pre-Sequel{f' (build {build})' if build else ''}"
    store = tps_store(tps) if store is None else store
    send = (f" A description of your files (names and sizes only, no game content) was saved in Borderlands 2's "
            f"sdk_mods folder as {os.path.basename(fingerprint)}: please send it to the mod's author, it tells what the mod "
            f"needs to support your version." if fingerprint else
            " Console: enforcer setup fingerprint, then send the file it writes to the mod's author.")
    if store == "linux":
        return (f"This is the native Linux version of the Pre-Sequel, whose files are not those of {made}, which the "
                f"release was made from. In Steam: the Pre-Sequel > Properties > Compatibility > 'Force the use of a "
                f"specific Steam Play compatibility tool' (any Proton): Steam then installs the Windows version in the "
                f"same folder (no need to play it). Then start Borderlands 2 again, or type enforcer setup build")
    if store == "steam":
        return (f"The release was made from {made}; verify the Pre-Sequel's files in Steam (Properties > Installed "
                f"Files > Verify integrity), then start Borderlands 2 again. If that does not help:" + send)
    return (f"{STORE_NAMES.get(store, STORE_NAMES[''])} were cooked differently from "
            f"{made}, which the release was made from, so Wilhelm cannot be built from them yet." + send)


def _mismatch_engines(sources: "Sources") -> set:
    out = set()
    for sid in sources.mismatched:
        try:
            out.add((sources._view(sid).fields or {}).get("engine"))
        except Exception:  # noqa: BLE001
            continue
    return out


def write_fingerprint(tps: str) -> str | None:
    """The fingerprint of the player's Pre-Sequel files (fingerprint.py) in sdk_mods; its path, or None."""
    try:
        from . import fingerprint
        out = os.path.join(OUT_ROOT, "sdk_mods", FINGERPRINT_NAME)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        _say(None, fingerprint.run(tps, out, manifest(), languages.ci_path))
        return out
    except Exception:  # noqa: BLE001  pace.Stopped included: the hint then says how to write one
        _say(None, "fingerprint failed: " + traceback.format_exc().splitlines()[-1])
        return None


def bl2_hint(names: list) -> str:
    return (f"Borderlands 2's own file {', '.join(names[:3])} (from Gaige's Mechromancer pack) is not the standard one, "
            f"so Wilhelm, who is partly built from it, cannot be. In Steam: Borderlands 2 > Properties > Installed Files "
            f"> Verify integrity, then start Borderlands 2 again. If another mod changes that file on purpose, it cannot "
            f"be used together with Wilhelm.")


def source_report(sources: Sources, tps: str | None, hint: str | None = None) -> list:
    """The build's lines on sources read another way, or of another version (one line per file, then the hint)."""
    out = []
    for sid, notes in sorted(sources.notes.items()):
        if sid not in sources.mismatched:
            out.append(f"read another way: {sid.split(':', 1)[1]}: {'; '.join(sorted(notes))}")
    if sources.mismatched:
        names = sorted(sid.rsplit("/", 1)[-1] for sid in sources.mismatched)
        game = "Borderlands 2" if all(sid.startswith("bl2:") for sid in sources.mismatched) else "Pre-Sequel"
        out.append(f"{len(names)} {game} file(s) on this PC are another version than the release's "
                   f"({', '.join(names[:4])}{' ...' if len(names) > 4 else ''}). {hint or version_hint(tps)}")
    return out


def build(status=None, paths=None, tps_root=None, stop=None, on_needed=None, all_needed=False) -> dict:
    """Build every missing or stale file now (any thread) and return what happened:
    {"built": [paths], "failed": [(path, why)], "skipped": [(path, why)], "ok": [paths already current],
     "created": [paths that did not exist before], "tps": TPS folder, "seconds": float}."""
    result = {}
    for result in build_steps(status, paths, tps_root, stop, result, on_needed, all_needed):
        pass
    return result


_stop = threading.Event()


def start_background(on_done=None, status=None, paths=None, on_needed=None, paced: bool = False,
                     all_needed: bool = False) -> bool:
    """build() in a daemon thread; on_done(result) and on_needed(result so far) are called from that thread. False when
    one is already running. paced: the thread works only inside pump() calls from the game thread (pace.py)."""
    global _thread
    if busy():
        return False
    _stop.clear()

    def run():
        res = {"built": [], "failed": [], "skipped": [], "ok": [], "created": [], "tps": None, "stopped": True}
        try:
            if paced:
                pace.begin()
            res = build(status, paths, stop=_stop, on_needed=on_needed, all_needed=all_needed)
        except pace.Stopped:
            _say(status, "stopped")
        except Exception:  # noqa: BLE001
            _say(status, "build failed: " + traceback.format_exc().splitlines()[-1])
        finally:
            if paced:
                pace.end()
        if on_done is not None:
            try:
                on_done(res)
            except Exception:  # noqa: BLE001
                _say(None, "on_done failed: " + traceback.format_exc().splitlines()[-1])
    _thread = threading.Thread(target=run, name="enforcer-assets", daemon=True)
    _thread.start()
    return True


def progress() -> dict:
    """A copy of the running build's progress (files and bytes, the roster's files on their own), with "roster": the
    fraction of the roster files' build done, weighted by cost() and moving within the file in hand."""
    with _lock:
        pr = dict(_progress)
    done = pr["units_done"]
    if pr["cur_needed"] and pr["cur_expect"]:
        here = pr["units"] - pr["cur_u0"]
        if pr["recipe_c0"] is not None:
            here += min(1.0, (pace.stats["checks"] - pr["recipe_c0"]) / RECIPE_CHECKS) * RECIPE_UNITS
        done += min(0.98 * pr["cur_expect"], here)
    pr["roster"] = min(1.0, done / pr["units_total"]) if pr["units_total"] else 0.0        # 0 until it is planned
    return pr


def busy() -> bool:
    return _thread is not None and _thread.is_alive()


def pump(budget: float) -> float:
    """Game thread, once a frame while a paced build runs: let it work about `budget` seconds (pace.pump)."""
    return pace.pump(budget)


def pending(path: str) -> bool:
    """The running build has still to write this file (a full path): the game must not open it yet."""
    with _lock:
        return bool(_pending) and os.path.normcase(os.path.abspath(path)) in _pending


def stop_background(wait: float = 0.0) -> bool:
    """Ask a running build to stop after the file it is writing; True when no build runs (any more) after `wait` s."""
    if not busy():
        return True
    _stop.set()
    pace.stop()                         # a paced worker drops the file in hand at its next checkpoint
    if wait > 0 and _thread is not None:
        _thread.join(wait)
    return not busy()


def last_result() -> dict:
    return dict(_last)


def needed_failures(result: dict) -> list:
    """The files his roster entry needs that the result did not make."""
    needed = {e["path"] for e in manifest()["targets"] if e.get("needed")} if has_manifest() else set()
    return [p for p, _ in result.get("failed", []) + result.get("skipped", []) if p in needed]


def status_text() -> str:
    if busy():
        with _lock:
            return f"building {_progress['done']}/{_progress['total']}: {_progress['current']}"
    if not has_manifest():
        return "development install (no assets manifest): files from tools/install.py"
    if removed():
        return "removed (enforcer setup build to put him back)"
    ok, todo = plan()
    need = [e["path"] for e in todo if e.get("needed")]
    out = f"{len(ok)} of {len(ok) + len(todo)} game files up to date; TPS: {find_tps() or 'not found'}"
    if need:
        out += f"; missing for the roster: {', '.join(p.rsplit('/', 1)[-1] for p in need[:4])}"
    if _last.get("failed"):
        out += f"; failed: {[p for p, _ in _last['failed']][:4]}"
    if _last.get("skipped"):
        out += f"; skipped: {[p for p, _ in _last['skipped']][:4]}"
    if _last.get("hint"):
        out += f". {_last['hint']}"
    return out


# --- removal ----------------------------------------------------------------------------------------------------------
# From inside the game, what the engine has open (the packages it loaded, the audio packs the DLC bundle mapped) cannot
# be deleted (WinError 32). Those go at the next launch, at import, before anything loads them (finish_removal). Saves
# are never touched. The marker (assets/removed.txt: "<pending|done> <manual|disabled>") says what is left to do and
# why: `enforcer setup remove` (manual) keeps him out until `enforcer setup build`; the mod turned off in MODS
# (disabled, setup.on_disable) is undone by turning it on again.
# The DLC folder's two stamp files go first: BL2's startup DLC scan lists a folder only when it has contver.bin, and a
# listed folder of ours with the mod off is what the compat pass reports as "Corrupt File" (a folder without the stamps
# is ignored however many locked packages are still in it).
STAMPS = ("Compat/contver.bin", "Compat/Config/WillowDlc.ini")


def removed() -> bool:
    return os.path.isfile(REMOVED_MARKER)


def removal_kind() -> tuple:
    """(state, kind) of the marker: ("pending" | "done", "manual" | "disabled"), or (None, None) without one."""
    if not removed():
        return None, None
    try:
        with open(REMOVED_MARKER, encoding="utf-8") as fh:
            words = fh.read().split()
    except OSError:
        words = []
    state = words[0] if words and words[0] in ("pending", "done") else "pending"
    kind = words[1] if len(words) > 1 and words[1] in ("manual", "disabled") else "manual"
    return state, kind


def ours_on_disk() -> bool:
    """Anything of ours below DLC/Wilhelm."""
    root = os.path.join(OUT_ROOT, *DLC_REL.split("/"))
    return os.path.isdir(root) and any(files for _, _, files in os.walk(root))


def stamps_on_disk() -> bool:
    root = os.path.join(OUT_ROOT, *DLC_REL.split("/"))
    return any(os.path.isfile(os.path.join(root, *rel.split("/"))) for rel in STAMPS)


def _delete_ours() -> tuple:
    """(deleted, [path: error]) over everything below DLC/Wilhelm (the two stamp files first), then the empty folders."""
    root = os.path.join(OUT_ROOT, *DLC_REL.split("/"))
    gone, kept = [], []
    if not os.path.isdir(root):
        return gone, kept
    for rel in STAMPS:
        p = os.path.join(root, *rel.split("/"))
        if not os.path.isfile(p):
            continue
        try:
            os.remove(p)
            gone.append(os.path.relpath(p, OUT_ROOT))
        except OSError as ex:
            kept.append(f"{os.path.relpath(p, OUT_ROOT)}: {ex.strerror or ex}")
    for d, _dirs, files in os.walk(root, topdown=False):
        for f in files:
            p = os.path.join(d, f)
            try:
                os.remove(p)
                gone.append(os.path.relpath(p, OUT_ROOT))
            except OSError as ex:
                kept.append(f"{os.path.relpath(p, OUT_ROOT)}: {ex.strerror or ex}")
        try:
            os.rmdir(d)
        except OSError:
            pass
    return gone, kept


def _mark(state: str, kind: str = "manual") -> None:
    os.makedirs(ASSETS_DIR, exist_ok=True)
    with open(REMOVED_MARKER, "w", encoding="utf-8") as fh:
        fh.write(f"{state} {kind}\n")


def remove(kind: str = "manual") -> dict:
    """Delete our DLC/Wilhelm folder (every file the builder or tools/install.py put there, the stamps first); what the
    game holds open goes at the next launch. Returns {"deleted": n, "pending": [paths], "text": one line}."""
    if busy():
        return {"deleted": 0, "pending": [], "text": "a build is running; wait for it"}
    gone, kept = _delete_ours()
    _mark("pending" if kept else "done", kind)
    text = f"removed {len(gone)} file(s) from {DLC_REL}"
    if kept:
        text += f"; {len(kept)} in use by the game go at the next launch, before it loads them"
    if kind == "manual":
        text += ". Saves are kept. Delete sdk_mods\\Enforcer to finish, or `enforcer setup build` to put him back."
    else:
        text += ". Saves are kept; turning the mod on again rebuilds him."
    return {"deleted": len(gone), "pending": kept, "text": text}


def finish_removal() -> str | None:
    """Complete a pending removal (at import nothing of ours is open yet). None when nothing was removed."""
    state, kind = removal_kind()
    if state is None:
        return None
    back = "`enforcer setup build` puts him back" if kind == "manual" else "turning the mod on puts him back"
    if state == "pending":
        gone, kept = _delete_ours()
        if kept:
            return f"removal pending: {len(kept)} file(s) could not be deleted ({kept[0]})"
        _mark("done", kind)
        return f"removal finished ({len(gone)} more file(s) deleted); {back}"
    return f"removed ({back})"


def clear_removal() -> None:
    if removed():
        try:
            os.remove(REMOVED_MARKER)
        except OSError:
            pass


# --- outside the game ---------------------------------------------------------------------------------------------------
def build_outside_game(game_root: str, out_root: str | None = None, tps_root: str | None = None, log=print) -> int:
    """0: everything built; 1: a file the roster needs failed or was skipped; 2: nothing could be built."""
    configure(game_root=game_root, out_root=out_root)
    if not os.path.isfile(os.path.join(GAME_ROOT, BL2_MARKER)):
        log(f"{GAME_ROOT} is not a Borderlands 2 folder (no {BL2_MARKER})")
        return 2
    if not has_manifest():
        log("no assets manifest beside this file: nothing to build")
        return 2
    tps = tps_root or find_tps()
    if not _is_tps(tps or ""):
        log("Borderlands: The Pre-Sequel was not found; pass --tps <folder>")
        return 2
    res = build(status=log, tps_root=tps)
    return 1 if needed_failures(res) else 0


if __name__ == "__main__":
    import argparse
    _ap = argparse.ArgumentParser(description="Build the Enforcer's game files outside the game.")
    _ap.add_argument("--game", required=True, help="the Borderlands 2 folder (its DLC packages are read)")
    _ap.add_argument("--out", help="where the files go (default: the game folder)")
    _ap.add_argument("--tps", help="the Pre-Sequel folder (default: found through Steam / Epic / GOG)")
    _a = _ap.parse_args()
    raise SystemExit(build_outside_game(_a.game, _a.out, _a.tps))
