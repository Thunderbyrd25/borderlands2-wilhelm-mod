"""
Parking Wilhelm's saves while the mod is off (2026-10-12; the user: an uninstall left his saves as "!Unloadable!" and
the main menu's default load of one showed BL2's "Unloadable Save Data" popup at every launch).

The file side only (no unrealsdk; saves.py is the in-game side, and `python savepark.py ...` runs this with the game
closed). A save of his is one whose class DLC package id (save field 45) is 28; nobody else's save is touched
(Jack 26, Zane 27, Nisha 31 and every official class keep theirs).

Where they go: <Documents>/My Games/Borderlands 2/WillowGame/EnforcerParkedSaves/<steam id>/, beside SaveData, not in
it: BL2 reads only SaveData/<id>/Save*.sav, Steam Cloud's BL2 rule is SaveData/<id>, and the mod's own folder
(sdk_mods/Enforcer) is replaced by every update. There: the parked SaveXXXX.sav (and its .sav.bak), manifest.json,
backups/ (every version of every save of his this ever moved, the last KEEP_BACKUPS per file; never emptied by a
restore), scan_cache.json (the class of each save by size and time, so a scan reads each file once).

Moves are copy -> re-read and compare SHA-1 -> rename into place -> only then delete the source.

Steam Cloud (measured on the user's folder 2026-10-12): files moved out of SaveData while the game was CLOSED came back
(SaveFFFA..FFFC were renamed offline on 10-06; Steam put them back with the cloud's whole-second timestamps), so a
park is always done in-game (the mod off in MODS, or at the import of a launch with the mod off): a file deleted
while the game runs is deleted from the cloud when it exits. A copy the cloud brings back anyway is parked again at
the next import with the mod off; it is kept as the parked one only when it is newer (modified time) than the parked
version, else it goes to backups only.

Collisions: while his saves are parked, BL2's new characters take "highest id in SaveData + 1", which can be one of
his ids. BL2 writes a save back under the SaveGameId inside it (field 20; Save98AD.sav with id 0xFFFD inside was
written back as SaveFFFD.sav), so a restore never overwrites and never leaves two files with one id: when the name
or the id is taken by another save, his save is renumbered (field 20 rewritten, savecodec.set_save_id, checked by
reading it back) to the lowest id no file in SaveData, no parked save and no Steam Cloud entry uses.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import struct
import time

try:
    from . import savecodec
except ImportError:
    import savecodec

HIS_PACKAGE_ID = 28
PARK_DIR_NAME = "EnforcerParkedSaves"
KEEP_BACKUPS = 6
# official classes: their saves never carry package id 28, so a scan reads only their first bytes
BASE_CLASSES = ("CharClass_Soldier", "CharClass_Siren", "CharClass_Mercenary", "CharClass_Assassin",
                "CharClass_Mechromancer", "CharClass_LilacPlayerClass")
OFFICIAL_PACKAGE_IDS = (None, 2, 6)          # the base four, Gaige, Krieg: a default save that always loads
_SAVE_RE = re.compile(r"^save([0-9a-f]{4})\.sav$", re.IGNORECASE)
STEAM_ID_BASE = 76561197960265728

_roots = {"save_root": None, "park_root": None, "steam_userdata": None}


# ---------------------------------------------------------------- where
def documents_dir() -> str:
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
        value, _ = winreg.QueryValueEx(key, "Personal")
        return os.path.expandvars(value)
    except Exception:  # noqa: BLE001
        return os.path.join(os.path.expanduser("~"), "Documents")


def set_roots(save_root=None, park_root=None, steam_userdata=None) -> None:
    """Tests and the CLI's --savedata: another SaveData folder (and its park folder beside it)."""
    _roots.update(save_root=save_root, park_root=park_root, steam_userdata=steam_userdata)


def save_root() -> str:
    return _roots["save_root"] or os.path.join(documents_dir(), "My Games", "Borderlands 2", "WillowGame", "SaveData")


def park_root() -> str:
    return _roots["park_root"] or os.path.join(os.path.dirname(save_root()), PARK_DIR_NAME)


def steam_dirs() -> list:
    """Every SaveData/<steam id> folder (all accounts on this PC: each is parked on its own)."""
    root = save_root()
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [os.path.join(root, n) for n in names if n.isdigit() and os.path.isdir(os.path.join(root, n))]


def park_dir(steam_dir: str) -> str:
    return os.path.join(park_root(), os.path.basename(steam_dir))


def save_name(file_id: int) -> str:
    return f"Save{file_id:04X}.sav"


def file_id_of(name: str):
    m = _SAVE_RE.match(os.path.basename(name))
    return int(m.group(1), 16) if m else None


# ---------------------------------------------------------------- small helpers
def _sha(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _read(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def _write_verified(path: str, data: bytes, mtime=None) -> None:
    """data -> path through path.tmp: written, flushed to disk, read back and compared, then renamed over."""
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    if _read(tmp) != data:
        os.remove(tmp)
        raise OSError(f"{tmp}: read-back differs")
    if mtime is not None:
        os.utime(tmp, (mtime, mtime))
    os.replace(tmp, path)
    if _sha(_read(path)) != _sha(data):
        raise OSError(f"{path}: differs after the rename")


def _remove_checked(path: str, keep_path: str, keep_sha: str) -> None:
    """Delete path only while keep_path holds keep_sha (the copy that replaces it)."""
    if not os.path.isfile(keep_path) or _sha(_read(keep_path)) != keep_sha:
        raise OSError(f"not deleting {path}: its copy {keep_path} is missing or differs")
    os.remove(path)


def _find(folder: str, name: str) -> str:
    """The path of `name` in folder whatever its case (older saves are save0003.sav), or ""."""
    want = name.lower()
    try:
        for n in os.listdir(folder):
            if n.lower() == want:
                return os.path.join(folder, n)
    except OSError:
        pass
    return ""


# ---------------------------------------------------------------- manifest + cache
def _load_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _write_verified(path, json.dumps(data, indent=2, sort_keys=True).encode("utf-8"))


def manifest(steam_dir: str) -> dict:
    m = _load_json(os.path.join(park_dir(steam_dir), "manifest.json"), {})
    m.setdefault("format", 1)
    m.setdefault("parked", {})
    m.setdefault("deferred", [])
    m.setdefault("last_saved", {})
    m.setdefault("events", [])
    return m


def _save_manifest(steam_dir: str, m: dict, lines: list) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    m["events"] = (m.get("events", []) + [f"{stamp} {x}" for x in lines])[-200:]
    _save_json(os.path.join(park_dir(steam_dir), "manifest.json"), m)


def _info(path: str, raw: bytes, cache: dict, full: bool = False) -> dict:
    """{'class', 'package_id', 'save_id', 'name', 'level'} of a save (cached by size + modified time). An official
    class's save is read only to its class name unless `full` (then 'save_id' is the id inside it)."""
    st = os.stat(path)
    key = os.path.basename(path).lower()
    sig = [st.st_size, st.st_mtime_ns]
    hit = cache.get(key)
    if hit and hit.get("sig") == sig and not (full and hit["info"].get("quick")):
        return hit["info"]
    cls = savecodec.save_class(raw).split(".")[-1]
    if cls in BASE_CLASSES and not full:
        info = {"class": cls, "package_id": None, "save_id": file_id_of(path), "name": "?", "level": 0, "quick": True}
    else:
        info = savecodec.save_info(raw)
    cache[key] = {"sig": sig, "info": info}
    return info


def scan(steam_dir: str, full: bool = False) -> list:
    """[(path, info or None, error)] for every Save*.sav in the folder (not the .bak files)."""
    cache_path = os.path.join(park_dir(steam_dir), "scan_cache.json")
    cache = _load_json(cache_path, {})
    out = []
    for path in sorted(glob.glob(os.path.join(steam_dir, "*.sav"))):
        if not os.path.basename(path).lower().startswith("save"):
            continue
        try:
            raw = _read(path)
            out.append((path, _info(path, raw, cache, full), None))
        except Exception as e:  # noqa: BLE001  unreadable: never his as far as we can tell, never touched
            out.append((path, None, str(e)))
    names = {os.path.basename(p).lower() for p, _i, _e in out}
    cache = {k: v for k, v in cache.items() if k in names}
    try:
        if out:
            _save_json(cache_path, cache)
    except OSError:
        pass
    return out


def his(info) -> bool:
    return info is not None and info.get("package_id") == HIS_PACKAGE_ID


# ---------------------------------------------------------------- backups
def _backup(steam_dir: str, name: str, raw: bytes, mtime: float, note: str = "") -> str:
    """Every version of his saves this moves, kept in backups/ (the newest KEEP_BACKUPS per file name)."""
    bdir = os.path.join(park_dir(steam_dir), "backups")
    os.makedirs(bdir, exist_ok=True)
    sha = _sha(raw)
    for p in glob.glob(os.path.join(bdir, f"{name}@*.{sha[:10]}*")):
        if _sha(_read(p)) == sha:
            return p
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(mtime))
    path = os.path.join(bdir, f"{name}@{stamp}.{sha[:10]}{('.' + note) if note else ''}")
    _write_verified(path, raw, mtime)
    versions = sorted(glob.glob(os.path.join(bdir, f"{name}@*")), key=os.path.getmtime)
    for old in versions[:-KEEP_BACKUPS]:
        os.remove(old)
    return path


# ---------------------------------------------------------------- park
def park(steam_dir: str, skip=(), why: str = "") -> list:
    """Move every save of his out of steam_dir (skip: file names to leave for now, e.g. the one being played).
    Returns log lines."""
    lines = []
    skip = {s.lower() for s in skip}
    pdir = park_dir(steam_dir)
    found = [(p, i) for p, i, _e in scan(steam_dir) if his(i)]
    m = manifest(steam_dir)
    deferred = []
    if not found and not m["deferred"]:
        return lines
    os.makedirs(pdir, exist_ok=True)
    for tmp in glob.glob(os.path.join(pdir, "*.tmp")):
        os.remove(tmp)
    for path, info in found:
        name = os.path.basename(path)
        key = name.lower()
        if key in skip:
            deferred.append(name)
            lines.append(f"{name} ({info['name']} L{info['level']}) left in SaveData for now: it is in use")
            continue
        try:
            lines.append(_park_one(steam_dir, m, path, info))
        except Exception as e:  # noqa: BLE001  that save stays where it is
            lines.append(f"{name}: not parked ({e})")
        bak = path + ".bak"
        if os.path.isfile(bak) and not os.path.isfile(path):
            try:
                raw = _read(bak)
                _backup(steam_dir, name + ".bak", raw, os.path.getmtime(bak))
                dst = os.path.join(pdir, name + ".bak")
                _write_verified(dst, raw, os.path.getmtime(bak))
                _remove_checked(bak, dst, _sha(raw))
            except Exception as e:  # noqa: BLE001
                lines.append(f"{name}.bak: not parked ({e})")
    m["deferred"] = deferred
    if why:
        lines = [f"park ({why}):"] + lines if lines else []
    if lines or found:
        _save_manifest(steam_dir, m, lines)
    return lines


def _park_one(steam_dir: str, m: dict, path: str, info: dict) -> str:
    name = os.path.basename(path)
    canon = save_name(file_id_of(name)) if file_id_of(name) is not None else name
    raw = _read(path)
    sha = _sha(raw)
    mtime = os.path.getmtime(path)
    kept = _backup(steam_dir, canon, raw, mtime)
    dst = os.path.join(park_dir(steam_dir), canon)
    entry = m["parked"].get(canon)
    what = f"{name} ({info.get('name')} L{info.get('level')})"
    if entry is not None and os.path.isfile(dst):
        if entry.get("sha1") == sha:
            _remove_checked(path, dst, sha)
            return f"{what}: the parked copy is the same file; this one (Steam Cloud's?) removed"
        if mtime <= entry.get("mtime", 0):
            _remove_checked(path, kept, sha)
            return f"{what}: older than the parked copy (Steam Cloud's?); kept in backups only"
    _write_verified(dst, raw, mtime)
    m["parked"][canon] = {"file": canon, "id": file_id_of(canon), "save_id": info.get("save_id"),
                          "name": info.get("name"), "level": info.get("level"), "sha1": sha, "mtime": mtime,
                          "size": len(raw), "parked_at": time.time()}
    _remove_checked(path, dst, sha)
    return f"{what}: parked" + (" (newer than the copy parked before)" if entry is not None else "")


# ---------------------------------------------------------------- the default save
def pick_default(steam_dir: str, exclude_ids=()) -> int | None:
    """The id of the newest save of an official class (it always loads, with any mod set): the main menu's default
    while his are parked. None when there is none."""
    best = None
    for path, info, _e in scan(steam_dir):
        fid = file_id_of(path)
        if info is None or fid is None or fid in exclude_ids or info.get("package_id") not in OFFICIAL_PACKAGE_IDS:
            continue
        if info.get("save_id") not in (None, fid):
            continue                 # its game would write it back under another name
        t = os.path.getmtime(path)
        if best is None or t > best[0]:
            best = (t, fid)
    return best[1] if best else None


def default_needs_change(steam_dir: str, current_id) -> int | None:
    """With setting 116 = current_id: the id to use instead when current_id names a parked (or deferred) save of his,
    else None. Records what it was, for the restore."""
    if current_id is None or current_id < 0:
        return None
    m = manifest(steam_dir)
    name = save_name(current_id)
    in_folder = _find(steam_dir, name)
    parked = name in m["parked"]
    if in_folder and not parked:
        return None
    if not parked and not in_folder:
        return None                  # a missing file only clears the menu's cache (ConditionalLoadDefaultSaveGame)
    new = pick_default(steam_dir, exclude_ids={current_id})
    if new is None:
        return None
    m["last_saved"] = {"was": current_id, "replacement": new, "at": time.time()}
    _save_manifest(steam_dir, m, [f"default save {name} (parked) -> {save_name(new)}"])
    return new


def default_while_not_ready(steam_dir: str, current_id) -> int | None:
    """The mod on but his files not ready this launch (an update's or a first install's rebuild at the main menu): when
    setting 116 names a save of his in SaveData, the id the menu's default load uses instead, this launch -- the newest
    official-class save, else an id no file has (BL2's own fallback then: OnLoadSaveGame "file not found" ->
    OnLoadLastSaveGame(0) -> the default new character, no popup). Nothing moves; the pointer goes back (and his save is
    loaded again) once setup.py has activated him, or at the next launch that finds him ready. None: nothing to do."""
    if current_id is None or current_id < 0:
        return None
    path = _find(steam_dir, save_name(current_id))
    if not path:
        return None
    try:
        if not his(savecodec.save_info(_read(path))):
            return None
    except Exception:  # noqa: BLE001  unreadable: BL2's own answer
        return None
    new = pick_default(steam_dir, exclude_ids={current_id})
    how = "the newest official-class save"
    if new is None:
        new = free_id(steam_dir, also={current_id})
        how = "no file (BL2 starts a new character)"
    m = manifest(steam_dir)
    m["last_saved"] = {"was": current_id, "replacement": new, "reason": "files not ready", "pending_restore": True,
                       "at": time.time()}
    _save_manifest(steam_dir, m, [f"default save {save_name(current_id)} (his files not ready) -> {save_name(new)} "
                                  f"({how})"])
    return new


def pending_resume(steam_dir: str):
    """(his save id, our replacement id) when a not-ready launch moved the default off his save, else None."""
    ls = manifest(steam_dir).get("last_saved") or {}
    if ls.get("reason") == "files not ready" and ls.get("pending_restore") is True and ls.get("was") is not None:
        return ls["was"], ls.get("replacement")
    return None


def default_to_restore(steam_dir: str, current_id) -> int | None:
    """After a restore: his save that was the default before the park, when setting 116 still holds our replacement."""
    m = manifest(steam_dir)
    ls = m.get("last_saved") or {}
    was = ls.get("restored_as", ls.get("was"))
    if was is None or ls.get("replacement") != current_id or ls.get("pending_restore") is not True:
        return None
    if not _find(steam_dir, save_name(was)):
        return None
    return was


def default_restored(steam_dir: str) -> None:
    m = manifest(steam_dir)
    m["last_saved"] = {}
    _save_manifest(steam_dir, m, ["default save set back to his"])


# ---------------------------------------------------------------- restore
def cloud_ids(steam_dir: str) -> set:
    """Save ids Steam Cloud knows for this account (userdata/<account>/49520/remotecache.vdf): a renumbered save never
    takes one, so a file the cloud sends back later cannot land on it."""
    out = set()
    try:
        account = int(os.path.basename(steam_dir)) - STEAM_ID_BASE
    except ValueError:
        return out
    roots = []
    if _roots["steam_userdata"]:
        roots.append(_roots["steam_userdata"])
    else:
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
            roots.append(os.path.join(winreg.QueryValueEx(key, "SteamPath")[0], "userdata"))
        except Exception:  # noqa: BLE001
            pass
        roots.append(r"C:\Program Files (x86)\Steam\userdata")
    for r in roots:
        path = os.path.join(r, str(account), "49520", "remotecache.vdf")
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        for mm in re.finditer(r"/save([0-9a-f]{4})\.sav(?:\.bak)?\"", text, re.IGNORECASE):
            out.add(int(mm.group(1), 16))
        break
    return out


def _used_ids(steam_dir: str) -> tuple:
    """(file name ids, ids inside the saves) of everything in SaveData now."""
    names, inside = set(), set()
    for path, info, _e in scan(steam_dir, full=True):
        fid = file_id_of(path)
        if fid is not None:
            names.add(fid)
        if info is not None and info.get("save_id") is not None:
            inside.add(info["save_id"])
    return names, inside


def free_id(steam_dir: str, also=()) -> int:
    names, inside = _used_ids(steam_dir)
    taken = names | inside | set(also) | cloud_ids(steam_dir)
    taken |= {e.get("id") for e in manifest(steam_dir)["parked"].values()}
    taken |= {e.get("save_id") for e in manifest(steam_dir)["parked"].values()}
    for i in range(1, 0xFFF0):
        if i not in taken:
            return i
    raise OSError("no free save id")


def restore(steam_dir: str, why: str = "") -> list:
    """Every parked save of his back into steam_dir. Never overwrites: a name or id now taken -> renumbered."""
    m = manifest(steam_dir)
    if not m["parked"]:
        return []
    lines = []
    pdir = park_dir(steam_dir)
    given = set()
    for canon in sorted(m["parked"]):
        entry = m["parked"][canon]
        try:
            line = _restore_one(steam_dir, m, canon, entry, given)
            lines.append(line)
            del m["parked"][canon]
        except Exception as e:  # noqa: BLE001  stays parked; tried again next time
            lines.append(f"{canon}: not restored ({e})")
    for tmp in glob.glob(os.path.join(pdir, "*.tmp")):
        os.remove(tmp)
    if why:
        lines = [f"restore ({why}):"] + lines
    if (m.get("last_saved") or {}).get("was") is not None:
        m["last_saved"]["pending_restore"] = True
    _save_manifest(steam_dir, m, lines)
    return lines


def _restore_one(steam_dir: str, m: dict, canon: str, entry: dict, given: set) -> str:
    src = os.path.join(park_dir(steam_dir), canon)
    raw = _read(src)
    sha = _sha(raw)
    if entry.get("sha1") not in (None, sha):
        entry["sha1"] = sha          # replaced by hand in the park folder: that file is what goes back
    info = savecodec.save_info(raw)
    what = f"{canon} ({info['name']} L{info['level']})"
    fid = file_id_of(canon)
    inner = info.get("save_id")
    mtime = entry.get("mtime") or os.path.getmtime(src)
    _backup(steam_dir, canon, raw, mtime)
    target = _find(steam_dir, canon)
    names, inside = _used_ids(steam_dir)
    if target:
        cur = _read(target)
        if _sha(cur) == sha:
            os.remove(src)
            _drop_bak(steam_dir, canon)
            return f"{what}: already back in SaveData (the same file)"
        try:
            cur_info = savecodec.save_info(cur)
        except Exception:  # noqa: BLE001
            cur_info = None
        if his(cur_info) and cur_info.get("save_id") == inner:
            # his own save under its own id (Steam Cloud's copy, or played elsewhere): the newer one stays there
            if os.path.getmtime(target) >= mtime:
                _backup(steam_dir, canon, raw, mtime, "parked-older")
                os.remove(src)
                _drop_bak(steam_dir, canon)
                return f"{what}: SaveData has a newer copy of him; the parked one is kept in backups"
            _backup(steam_dir, canon, cur, os.path.getmtime(target), "older")
            _write_verified(target, raw, mtime)
            os.remove(src)
            _drop_bak(steam_dir, canon)
            return f"{what}: restored over an older copy of him (that one kept in backups)"
    # taken: the name, or its id by another file's name or the id inside another file (BL2 writes a save back under
    # the id inside it). No save of his is in SaveData under this name, so any use is someone else's.
    taken = names | inside | given
    clash = bool(target) or fid in taken or inner in taken
    if not clash and inner == fid:
        dst = os.path.join(steam_dir, canon)
        _write_verified(dst, raw, mtime)
        given.add(fid)
        _restore_bak(steam_dir, canon, dst)
        os.remove(src)
        _fix_last_saved(m, fid, fid)
        return f"{what}: restored"
    new_id = free_id(steam_dir, also=given | {fid, inner})
    new_raw = savecodec.set_save_id(raw, new_id)
    new_name = save_name(new_id)
    dst = os.path.join(steam_dir, new_name)
    if _find(steam_dir, new_name):
        raise OSError(f"{new_name} exists")
    _write_verified(dst, new_raw)
    given.add(new_id)
    _backup(steam_dir, new_name, new_raw, os.path.getmtime(dst), "renumbered")
    os.remove(src)
    _drop_bak(steam_dir, canon)
    _fix_last_saved(m, fid, new_id)
    why = f"{canon} is taken by another save" if target else f"id {inner:04X} is in use"
    return f"{what}: restored as {new_name} ({why}; its SaveGameId rewritten to {new_id:04X})"


def _restore_bak(steam_dir: str, canon: str, dst: str) -> None:
    src = os.path.join(park_dir(steam_dir), canon + ".bak")
    if not os.path.isfile(src):
        return
    if os.path.exists(dst + ".bak"):
        os.remove(src)               # in backups/ already; SaveData's own .bak stays
        return
    raw = _read(src)
    _write_verified(dst + ".bak", raw, os.path.getmtime(src))
    os.remove(src)


def _drop_bak(steam_dir: str, canon: str) -> None:
    src = os.path.join(park_dir(steam_dir), canon + ".bak")
    if os.path.isfile(src):
        os.remove(src)               # its bytes are in backups/ (parked with _backup)


def _fix_last_saved(m: dict, old_id: int, new_id: int) -> None:
    ls = m.get("last_saved") or {}
    if ls.get("was") == old_id:
        ls["restored_as"] = new_id


# ---------------------------------------------------------------- status
def status_lines() -> list:
    out = [f"save folder {save_root()}; parked saves in {park_root()}"]
    for d in steam_dirs():
        m = manifest(d)
        in_folder = [(p, i) for p, i, _e in scan(d) if his(i)]
        sid = os.path.basename(d)
        out.append(f"{sid}: {len(in_folder)} save(s) of his in SaveData, {len(m['parked'])} parked")
        for p, i in in_folder:
            out.append(f"  in SaveData: {os.path.basename(p)} {i.get('name')} L{i.get('level')}")
        for canon, e in sorted(m["parked"].items()):
            out.append(f"  parked: {canon} {e.get('name')} L{e.get('level')} "
                       f"(parked {time.strftime('%Y-%m-%d %H:%M', time.localtime(e.get('parked_at', 0)))})")
        if m["deferred"]:
            out.append(f"  waiting to be parked: {', '.join(m['deferred'])}")
        if m.get("last_saved"):
            out.append(f"  default save: {m['last_saved']}")
    return out


# ---------------------------------------------------------------- offline (the game closed)
def _game_running() -> bool:
    try:
        import subprocess
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Borderlands2.exe", "/NH"], capture_output=True,
                             text=True).stdout
        return "Borderlands2.exe" in out
    except OSError:
        return False


def offline_fix_default(steam_dir: str) -> str:
    """The fallback with the game closed: profile.bin's setting 116 moved off a parked save (backed up first)."""
    prof = os.path.join(steam_dir, "profile.bin")
    if not os.path.isfile(prof):
        return "no profile.bin"
    raw = _read(prof)
    cur = savecodec.profile_last_saved_id(raw)
    new = default_needs_change(steam_dir, cur)
    if new is None:
        return f"default save {cur} kept"
    _backup(steam_dir, "profile.bin", raw, os.path.getmtime(prof))
    _write_verified(prof, savecodec.profile_with_last_saved_id(raw, new))
    return f"profile.bin: default save {save_name(cur)} -> {save_name(new)}"


def offline_restore_default(steam_dir: str) -> str:
    prof = os.path.join(steam_dir, "profile.bin")
    if not os.path.isfile(prof):
        return "no profile.bin"
    raw = _read(prof)
    cur = savecodec.profile_last_saved_id(raw)
    was = default_to_restore(steam_dir, cur)
    if was is None:
        return f"default save {cur} kept"
    _backup(steam_dir, "profile.bin", raw, os.path.getmtime(prof))
    _write_verified(prof, savecodec.profile_with_last_saved_id(raw, was))
    default_restored(steam_dir)
    return f"profile.bin: default save back to {save_name(was)}"


def main(argv: list) -> int:
    """python savepark.py status|park|restore [--savedata DIR] [--park DIR] [--steam-userdata DIR] [--force]"""
    args = list(argv)

    def opt(flag):
        if flag in args:
            i = args.index(flag)
            val = args[i + 1]
            del args[i:i + 2]
            return val
        return None
    sd, pk, su = opt("--savedata"), opt("--park"), opt("--steam-userdata")
    force = "--force" in args
    if force:
        args.remove("--force")
    set_roots(sd, pk, su)
    what = args[0] if args else "status"
    if what != "status" and sd is None and _game_running() and not force:
        print("Borderlands 2 is running: use `enforcer saves ...` in the game's console instead")
        return 1
    for d in steam_dirs():
        if what == "park":
            for x in park(d, why="command line"):
                print(x)
            print(offline_fix_default(d))
        elif what == "restore":
            for x in restore(d, why="command line"):
                print(x)
            print(offline_restore_default(d))
    if what == "status" or what not in ("park", "restore"):
        for x in status_lines():
            print(x)
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
