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

The module is the builder only. Call shape (for the mod, the console and, next, the no-restart first launch):

    plan(paths=None) -> (up to date, to build)            manifest entries, by the on-disk check
    build(status=None, paths=None, tps_root=None, stop=None) -> result dict
          any thread; status(line) gets progress lines; result: {"built", "failed", "skipped", "ok", "created", "tps"}
    build_steps(...)                                      the same as a generator: one step per file, for a caller
                                                          that wants to spread the work over ticks
    start_background(on_done=None, status=None)           build() in a daemon thread; on_done(result) from it
    needed_ready() -> True | False | None                 the roster's files present and current (None: no manifest,
                                                          a dev install; the caller checks the files itself)
    status_text(), find_tps(), set_tps_path(), remove(), finish_removal(), clear_removal()

Nothing here decides what a newly built file means for this launch (the engine lists its package files at startup):
`result["created"]` names the files that did not exist before, and the caller decides.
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
    from . import upkinflate
except ImportError:                                   # dev tools and tests import this as a plain module
    import upkinflate

TAG = "[Enforcer] setup:"
MOD_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(MOD_DIR, "assets")
GAME_ROOT = os.path.abspath(os.path.join(MOD_DIR, os.pardir, os.pardir))     # sdk_mods/Enforcer -> the game folder
OUT_ROOT = GAME_ROOT                                  # where built files go (configure() redirects it for a test)
DLC_REL = "DLC/Wilhelm"                               # everything we build is below this folder
MANIFEST = os.path.join(ASSETS_DIR, "assets_manifest.json")
TPS_PATH_FILE = os.path.join(ASSETS_DIR, "tps_path.txt")
REMOVED_MARKER = os.path.join(ASSETS_DIR, "removed.txt")
STATE_NAME = "enforcer_build.json"                    # in DLC/Wilhelm: {path: [size, mtime_ns, sha1]} of what we wrote
TPS_MARKER = os.path.join("WillowGame", "CookedPCConsole", "GD_Enforcer_Streaming_SF.upk")
BL2_MARKER = os.path.join("Binaries", "Win32", "Borderlands2.exe")
MAGIC = b"EFD1"
CACHE_BUDGET = 192 << 20                              # inflated segments kept between reads

_manifest = None
_lock = threading.Lock()
_thread = None
_progress = {"phase": "idle", "done": 0, "total": 0, "current": ""}
_last = {}                                            # the last build's result
_lines = []                                           # log lines from the build thread, for the game thread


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
            h.update(chunk)
    return h.hexdigest()


# --- where TPS is (the Jack mod's lookup) ------------------------------------------------------------------------------
def _is_tps(root: str) -> bool:
    return bool(root) and os.path.isfile(os.path.join(root, TPS_MARKER))


def _tps_under(root: str, depth: int = 2) -> str | None:
    """The TPS folder at `root` or up to `depth` folders below it: a store's record can point at a bundle folder that
    holds the game in a subfolder (the Epic Handsome Collection)."""
    if not root or not os.path.isdir(root):
        return None
    if _is_tps(root):
        return root
    if depth <= 0:
        return None
    try:
        subs = [os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)) and not d.startswith(".")]
    except OSError:
        return None
    for sub in subs:
        if "presequel" in sub.lower().replace(" ", "").replace("-", "") and _is_tps(sub):
            return sub
    for sub in subs:
        found = _tps_under(sub, depth - 1)
        if found:
            return found
    return None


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
    libs = set(roots)
    for r in list(roots):
        vdf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            try:
                with open(vdf, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    libs.add(os.path.normpath(m.group(1).replace("\\\\", "\\")))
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
        found = _tps_under(c)
        if found:
            return os.path.normpath(found)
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
    each segment's file bytes checked against the manifest before use."""

    def __init__(self, tps_root: str):
        self.roots = {"tps": tps_root, "bl2": GAME_ROOT}
        self.paths = {}
        self.cache = {}          # (sid, segment index) -> bytes, insertion-ordered for eviction
        self.cached = 0
        self.handles = {}

    def close(self) -> None:
        for fh in self.handles.values():
            try:
                fh.close()
            except OSError:
                pass
        self.handles.clear()
        self.cache.clear()
        self.cached = 0

    def resolve(self, sid: str) -> str | None:
        if sid in self.paths:
            return self.paths[sid]
        entry = manifest()["sources"][sid]
        root = self.roots[entry["store"]]
        found = None
        for rel in entry["paths"]:
            p = os.path.join(root, *rel.split("/"))
            if os.path.isfile(p):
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
                raise SourceMismatch(sid, f"bytes at {foff} are not the expected data")
            if codec == "raw":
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
        self.cache[key] = data
        self.cached += len(data)
        while self.cached > CACHE_BUDGET and len(self.cache) > 1:
            old = next(iter(self.cache))
            self.cached -= len(self.cache.pop(old))
        return data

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
            data = self._segment(sid, k)
            a = pos - segs[k][0]
            take = min(end, segs[k][0] + segs[k][1]) - pos
            out += data[a:a + take]
            pos += take
            k += 1
        return bytes(out)


class SourceMismatch(ValueError):
    def __init__(self, sid: str, why: str):
        super().__init__(f"{sid.split(':', 1)[1]}: {why} (your copy differs from the one the release was made with)")
        self.sid = sid


def apply_delta(name: str, sids: list, sources: Sources) -> bytes:
    with open(os.path.join(ASSETS_DIR, name), "rb") as fh:
        blob = fh.read()
    if blob[:4] != MAGIC:
        raise ValueError(f"{name}: not a delta")
    ops = zlib.decompress(blob[4:])
    out = bytearray()
    p, n = 0, len(ops)
    while p < n:
        kind = ops[p]
        p += 1
        if kind == 0x4C:                                         # 'L': our bytes
            length = struct.unpack_from("<I", ops, p)[0]
            p += 4
            out += ops[p:p + length]
            p += length
        elif kind == 0x43:                                       # 'C': a copy out of a source
            si, off, length = struct.unpack_from("<HQI", ops, p)
            p += 14
            out += sources.read(sids[si], off, length)
        else:
            raise ValueError(f"{name}: bad op {kind} at {p - 1}")
    return bytes(out)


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
        blob = apply_delta(inp["delta"], inp["sources"], sources)
        if len(blob) != inp["size"] or hashlib.sha1(blob).hexdigest() != inp["sha1"]:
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


def needed_ready() -> bool | None:
    """The files his roster entry needs (manifest "needed") are present and current; None without a manifest (a dev
    install: tools/install.py put the files, the caller checks them itself)."""
    if not has_manifest():
        return None
    if removed():
        return False
    state = read_state()
    return all(target_ok(e, state) for e in manifest()["targets"] if e.get("needed"))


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


def build_steps(status=None, paths=None, tps_root=None, stop=None, result=None):
    """build() one file per step (a generator): yields the result dict after each target. The caller may stop iterating
    at any step; the record is written as files land, so the next call picks up where this one stopped."""
    t0 = time.time()
    result = result if result is not None else {}
    result.update({"built": [], "failed": [], "skipped": [], "ok": [], "created": [], "tps": None, "seconds": 0.0})
    if not has_manifest():
        _say(status, "no assets manifest (a development install): nothing to build")
        result["skipped"].append(("*", "no manifest"))
        yield result
        return
    ok, todo = plan(paths)
    result["ok"] = [e["path"] for e in ok]
    if not todo:
        _say(status, f"all {len(ok)} files present and current")
        yield result
        return
    tps = tps_root or find_tps()
    result["tps"] = tps
    if tps is None:
        _say(status, "Borderlands: The Pre-Sequel was not found; tell the mod where it is: enforcer setup path <folder>")
        result["skipped"] += [(e["path"], "Pre-Sequel not found") for e in todo]
        yield result
        return
    _say(status, f"building {len(todo)} of {len(ok) + len(todo)} files from {tps}")
    sources = Sources(tps)
    state = read_state()
    with _lock:
        _progress.update({"phase": "building", "done": 0, "total": len(todo), "current": ""})
    try:
        for e in todo:
            if stop is not None and stop.is_set():
                result["skipped"] += [(x["path"], "stopped") for x in todo if x["path"] not in
                                      {p for p in result["built"]} | {p for p, _ in result["failed"]} | {p for p, _ in result["skipped"]}]
                _say(status, "stopped")
                break
            with _lock:
                _progress["current"] = e["path"]
            gone = [sid for sid in entry_sources(e) if sources.resolve(sid) is None]
            if gone:
                why = "needs " + ", ".join(g.split(":", 1)[1] for g in gone[:3])
                result["skipped"].append((e["path"], why))
                _say(status, f"skipped {e['path']}: {why}")
            else:
                t1 = time.time()
                try:
                    data = build_bytes(e, sources)
                    if len(data) != e["size"] or hashlib.sha1(data).hexdigest() != e["sha1"]:
                        raise ValueError(f"built {len(data)} B, hash mismatch (a source file differs from the one the release was made with)")
                    if _write_file(e, data):
                        result["created"].append(e["path"])
                    _record(e, state)
                    _write_state(state)
                    result["built"].append(e["path"])
                    _say(status, f"built {e['path']} ({e['size'] / 1e6:.1f} MB, {time.time() - t1:.1f}s)")
                except Exception as ex:  # noqa: BLE001
                    msg = str(ex) if isinstance(ex, (ValueError, OSError)) else traceback.format_exc().splitlines()[-1]
                    result["failed"].append((e["path"], msg))
                    _say(status, f"FAILED {e['path']}: {msg}")
            with _lock:
                _progress["done"] += 1
            result["seconds"] = time.time() - t0
            yield result
    finally:
        sources.close()
        with _lock:
            _progress.update({"phase": "done", "current": ""})
        result["seconds"] = time.time() - t0
        _last.clear()
        _last.update(result)
        _say(status, f"{len(result['built'])} built, {len(result['failed'])} failed, {len(result['skipped'])} skipped "
                     f"in {result['seconds']:.0f}s")


def build(status=None, paths=None, tps_root=None, stop=None) -> dict:
    """Build every missing or stale file now (any thread) and return what happened:
    {"built": [paths], "failed": [(path, why)], "skipped": [(path, why)], "ok": [paths already current],
     "created": [paths that did not exist before], "tps": TPS folder, "seconds": float}."""
    result = {}
    for result in build_steps(status, paths, tps_root, stop, result):
        pass
    return result


def start_background(on_done=None, status=None, paths=None) -> bool:
    """build() in a daemon thread; on_done(result) is called from that thread. False when one is already running."""
    global _thread
    if busy():
        return False

    def run():
        res = build(status, paths)
        if on_done is not None:
            try:
                on_done(res)
            except Exception:  # noqa: BLE001
                _say(None, "on_done failed: " + traceback.format_exc().splitlines()[-1])
    _thread = threading.Thread(target=run, name="enforcer-assets", daemon=True)
    _thread.start()
    return True


def busy() -> bool:
    return _thread is not None and _thread.is_alive()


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
    return out


# --- removal ----------------------------------------------------------------------------------------------------------
# From inside the game, what the engine has open (the packages it loaded, the audio packs the DLC bundle mapped) cannot
# be deleted (WinError 32). Those go at the next launch, at import, before anything loads them (finish_removal); the
# marker also stops the next launch from building him again until `enforcer setup build`. Saves are never touched.
def removed() -> bool:
    return os.path.isfile(REMOVED_MARKER)


def _delete_ours() -> tuple:
    """(deleted, [path: error]) over everything below DLC/Wilhelm, then the empty folders."""
    root = os.path.join(OUT_ROOT, *DLC_REL.split("/"))
    gone, kept = [], []
    if not os.path.isdir(root):
        return gone, kept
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


def _mark(state: str) -> None:
    os.makedirs(ASSETS_DIR, exist_ok=True)
    with open(REMOVED_MARKER, "w", encoding="utf-8") as fh:
        fh.write(state + "\n")


def remove() -> dict:
    """Delete our DLC/Wilhelm folder (every file the builder or tools/install.py put there); what the game holds open
    goes at the next launch. Returns {"deleted": n, "pending": [paths], "text": one line}."""
    if busy():
        return {"deleted": 0, "pending": [], "text": "a build is running; wait for it"}
    gone, kept = _delete_ours()
    _mark("pending" if kept else "done")
    text = f"removed {len(gone)} file(s) from {DLC_REL}"
    if kept:
        text += f"; {len(kept)} in use by the game go at the next launch, before it loads them"
    text += ". Saves are kept. Delete sdk_mods\\Enforcer to finish, or `enforcer setup build` to put him back."
    return {"deleted": len(gone), "pending": kept, "text": text}


def finish_removal() -> str | None:
    """At import: complete a pending removal (nothing of ours is open yet). None when nothing was removed."""
    if not removed():
        return None
    try:
        with open(REMOVED_MARKER, encoding="utf-8") as fh:
            state = fh.read().strip()
    except OSError:
        state = "pending"
    if state == "pending":
        gone, kept = _delete_ours()
        if kept:
            return f"removal pending: {len(kept)} file(s) could not be deleted ({kept[0]})"
        _mark("done")
        return f"removal finished ({len(gone)} more file(s) deleted); `enforcer setup build` puts him back"
    return "removed (`enforcer setup build` puts him back)"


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
