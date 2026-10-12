"""
Wilhelm's sound: DLC/Wilhelm/Compat installed as a DLC bundle, and his banks bound to his events.

tools/wilhelm_audio.py builds the folder from the player's TPS files: Audio/Audio_Banks_wilhelm.pck (bank
GD_Wilhelm_SF_SFX, TPS's GD_Enforcer_Streaming_SF_SFX renamed for our file), English(US)/Audio_Banks_wilhelm.pck
(GD_Wilhelm_SF_Voice), the streaming packs, contver.bin and Config/WillowDlc.ini (PackageId 28). His package
definition's DLCName is "Wilhelm" (character.py), which is what the engine formats Audio_Banks_%s.pck from.

Mounting is the Jack mod's dlcbundle.py route (measured there, 2026-09-12..22):
- the native scan finds the folder but flags it corrupt (no Steam app) and nothing installs it; the late compat pass
  (InstallAllDLC, 10-50 s after the menu appears) is too late, so the bundle is handed to
  DownloadableContentManager.InstallNamedDLC at FrontendGFxMovie:Start (never earlier: an install while the engine
  still links startup packages crashes, "Linker object ... mislinked!"); its ContentPackages stay empty (our packages
  are loaded by path; listing resident ones relinks them);
- a seek-free package makes its <file>_SFX / _Voice bank objects when it loads, from the packs mapped at that
  moment, and a bank made before the install stays empty for the session: so GD_Wilhelm_SF waits for the install
  (package.py) when the folder is present;
- when the compat pass does run, the native scan's (corrupt-flagged) entry for our folder is replaced in place by a
  clean one -- also while the mod is off (ALWAYS_ON_HOOKS, enabled at import, never by the mod's enable/disable): a
  corrupt-flagged entry the pass installs is BL2's "Corrupt File" popup (WillowGFxMoviePressStart.DlcRefreshComplete
  -> HasUnseenCorruptContent -> ShowCorruptDlcOkBox). Its POST runs a removal that waited for the pass (setup.py);
- once his banks exist, every event of theirs gets RequiredBank pointed at them (dlcbundle.bind), a safety net for
  events loaded before the bank.
"""
import os
import struct
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character
from .wwise_bank_tool import Bank, Pck, fnv1_32

DLC_NAME = "wilhelm"
DLC_FOLDER = "Wilhelm"
FRIENDLY_NAME = "Wilhelm"
DLC_REL = f"../../DLC/{DLC_FOLDER}"
COMPAT_DIR = os.path.join(character.GAME_ROOT, "DLC", DLC_FOLDER, "Compat")
BANK_BASE = "GD_Wilhelm_SF"
_state = {"installed": False, "via": None, "kinds": None, "events": None, "logged": set()}


def _log(msg: str) -> None:
    character.diag(f"audio: {msg}")


def content_files() -> list:
    """Every pack, the version stamp and the ini, in the engine's own spelling (backslashes, relative)."""
    out = []
    for d, _, files in os.walk(COMPAT_DIR):
        rel = os.path.relpath(d, COMPAT_DIR)
        if rel.split(os.sep)[0] == "Content":
            continue
        for f in sorted(files):
            if f.endswith((".pck", ".bin", ".ini")):
                out.append(f if rel == "." else os.path.join(rel, f).replace("/", "\\"))
    return out


def on_disk() -> bool:
    return os.path.isfile(os.path.join(COMPAT_DIR, "Audio", f"Audio_Banks_{DLC_NAME}.pck")) and \
        os.path.isfile(os.path.join(COMPAT_DIR, "contver.bin"))


def installed() -> bool:
    return _state["installed"]


def reset_after_build() -> None:
    """His packs were (re)built this launch: forget what was read while they were missing."""
    _state["kinds"] = None
    _state["events"] = None


def wants_defer() -> bool:
    """His package should wait for the install (so his banks are made from the mounted packs)."""
    return on_disk() and not _state["installed"]


# ---------------------------------------------------------------- the bundle (dlcbundle.make_bundle)
def _version_stamps():
    with open(os.path.join(COMPAT_DIR, "contver.bin"), "rb") as fh:
        data = fh.read()
    n = struct.unpack_from("<i", data, 0)[0]
    engine, a, b, c, d = struct.unpack_from("<Iiiii", data, 4 + n)
    return engine, (a, b, c, d)


def _new_bundle_struct():
    fn = unrealsdk.find_object("Function", "Engine.DownloadableContentManager:InstallNamedDLC")
    for prop in fn._properties():
        if str(prop.Name) == "NamedDLCBundle":
            st = prop.Struct
            try:
                return unrealsdk.make_struct(st._path_name(), True)
            except Exception:  # noqa: BLE001
                return unrealsdk.make_struct(str(st.Name))
    raise RuntimeError("InstallNamedDLC has no NamedDLCBundle parameter")


def make_bundle(template=None):
    bundle = _new_bundle_struct()
    if template is not None:
        engine = template.NameInfo.EngineVersion
        guid = tuple(getattr(template.NameInfo.CookedVersionID, f) for f in ("A", "B", "C", "D"))
        for field in ("NamedContentType", "ContentType", "UserIndex", "DeviceID"):
            try:
                setattr(bundle, field, getattr(template, field))
            except Exception:  # noqa: BLE001
                pass
    else:
        engine, guid = _version_stamps()
    bundle.NameInfo.ContentName = DLC_NAME
    bundle.NameInfo.EngineVersion = engine
    for field, value in zip(("A", "B", "C", "D"), guid):
        setattr(bundle.NameInfo.CookedVersionID, field, value)
    bundle.LicenseMask = 1
    bundle.bIsCorrupt = False
    bundle.FriendlyName = FRIENDLY_NAME
    bundle.Filename = ""
    bundle.ContentPath = f"{DLC_REL}\\Compat"
    bundle.ContentPackages = []
    bundle.ContentFiles = [f"{DLC_REL}\\Compat\\{f}" for f in content_files()]
    bundle.CachedAppIdInfo = []
    bundle.TOCInfo.TOC = ""
    bundle.TOCInfo.RootPath = ""
    bundle.TOCInfo.Path = ""
    return bundle


def _live(cls: str):
    for o in unrealsdk.find_all(cls):
        if "Default__" not in o._path_name():
            return o
    return None


def _find_named(bundles, name: str):
    for b in bundles:
        try:
            if str(b.NameInfo.ContentName).lower() == name:
                return b
        except Exception:  # noqa: BLE001
            pass
    return None


def _is_mapped() -> bool:
    return all(v and not v.startswith("?") for v in mapped().values())


def held_open(path: str) -> bool | None:
    """Whether some process holds the file open (the engine's Wwise IO keeps a mounted pack open: the rename-lock test
    of the CV port, without renaming anything): an exclusive open fails with a sharing violation. None: no answer."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                    wintypes.DWORD, wintypes.HANDLE]
        k32.CreateFileW.restype = wintypes.HANDLE
        h = k32.CreateFileW(path, 0x80000000, 0, None, 3, 0x80, None)      # GENERIC_READ, no sharing, OPEN_EXISTING
        if h in (None, wintypes.HANDLE(-1).value, -1):
            return ctypes.get_last_error() == 32                         # ERROR_SHARING_VIOLATION: open elsewhere
        k32.CloseHandle(h)
        return False
    except Exception:  # noqa: BLE001
        return None


def mounted() -> bool | None:
    """His SFX pack is open in the engine (mounted for Wwise), not just mapped to a path."""
    return held_open(os.path.join(COMPAT_DIR, "Audio", f"Audio_Banks_{DLC_NAME}.pck"))


def install_now(where: str, force: bool = False) -> bool:
    """InstallNamedDLC for our folder unless the engine already maps his packs (after the compat pass's install, which
    ran before his registration, it does not). force: install again all the same.

    Restartless sessions (2026-10-12: mapped, banks bound, and not a sound): a launch that finds our folder at startup
    installs it twice, once at the compat pass (before his registration) and once registered at the main menu, and
    his packs play; a folder built during the session got one registered install only: the path was mapped, the packs
    never opened. setup.activate now installs the bundle once before his registration, as the compat pass does, and
    the registered install follows; mounted() then checks the pack is actually open, and one more install is tried
    when it is not (before his package loads: banks made from unmounted packs stay silent for the session)."""
    if not on_disk() or _state.get("hold"):
        return False                     # hold: setup.activate's batch install comes first
    if _state["installed"] and _is_mapped() and not force:
        return True
    manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
    if manager is None:
        _log(f"no DLC manager yet at {where}")
        return False
    try:
        enumerator = _live("DownloadableContentEnumerator") or _live("DevelopmentDownloadableContentEnumerator")
        template = _find_named(list(enumerator.NamedDLCCompatibilityBundles), "tulip") if enumerator else None
        bundle = make_bundle(template)
        result = manager.InstallNamedDLC(NamedDLCBundle=bundle)
        _state.update(installed=True, via=f"InstallNamedDLC at {where}")
        try:
            res = str(result[0] if isinstance(result, tuple) else result)
        except Exception:  # noqa: BLE001
            res = "?"
        m = mounted() if character.registered() else None
        _log(f"InstallNamedDLC('{DLC_NAME}') -> {res} at {where}; {len(content_files())} files; mapped: {mapped()}; "
             f"pack open in the engine: {m}")
        return True
    except Exception:  # noqa: BLE001
        _log("InstallNamedDLC failed: " + traceback.format_exc().splitlines()[-1])
        return False


def install_batch(where: str) -> bool | None:
    """The compat pass's own install for our folder alone, after his registration: DownloadableContentManager.
    InstallDLCs(DLCBundles, NamedDLCCompatibilityBundles, NamedDLCBundles, OldCompatibilityBundles), which
    DownloadableContentEnumerator.InstallAllDLC calls with the scan's lists (decompiled). Measured 2026-10-12: a
    registered InstallNamedDLC maps his packs' path but never opens them, however often (restartless session silent);
    a launch with his folder at startup is registered at import, before the compat pass, and plays: the batch install
    with his package definition registered is what opens them. Called with our entry only (the enumerator's own
    lists, and every other mod's InstallAllDLC hooks, are left alone). Returns mounted() afterwards."""
    if not on_disk():
        return None
    manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
    if manager is None:
        _log(f"no DLC manager at {where}")
        return None
    try:
        enumerator = _live("DownloadableContentEnumerator") or _live("DevelopmentDownloadableContentEnumerator")
        template = _find_named(list(enumerator.NamedDLCCompatibilityBundles), "tulip") if enumerator else None
        manager.InstallDLCs(DLCBundles=[], NamedDLCCompatibilityBundles=[make_bundle(template)], NamedDLCBundles=[],
                            OldCompatibilityBundles=[])
        _state.update(installed=True, via=f"InstallDLCs at {where}")
        m = mounted()
        _log(f"InstallDLCs (our folder alone) at {where}: mapped {mapped()}; pack open in the engine: {m}")
        return m
    except Exception:  # noqa: BLE001
        _log("InstallDLCs failed: " + traceback.format_exc().splitlines()[-1])
        return None


def compat_installed() -> bool:
    """A real compat pass (InstallAllDLC over the enumerator's scan) has installed our folder, with his packs, this
    launch. Measured 2026-10-12: only that pass makes his packs openable; a hand-made InstallDLCs / InstallNamedDLC
    for a folder no pass installed maps nothing (mod turned on mid-session: silent)."""
    return bool(_state.get("compat_installed"))


def request_compat_pass(why: str) -> bool:
    """BL2's own DLC refresh, the one it runs at a level load: DownloadableContentManager.RefreshDLC (decompiled) ->
    the enumerator's native FindDLC scans the DLC folders again (ours has contver.bin now: it is listed, flagged
    corrupt) -> RefreshDLCComplete -> InstallAllDLC, where our always-on hook swaps in our entry and the pass installs
    it. Asynchronous: compat_installed() turns True when it has run. False when the manager is busy (ask again)."""
    manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
    enumerator = _live("DownloadableContentEnumerator") or _live("DevelopmentDownloadableContentEnumerator")
    if manager is None or enumerator is None:
        _log(f"DLC refresh ({why}): no manager / enumerator")
        return False
    try:
        enumerator.SetNeedsRefresh(True)
        started = bool(manager.RefreshDLC(True, False))
        _log(f"DLC refresh asked for ({why}): {'started' if started else 'the manager is busy'}")
        return started
    except Exception:  # noqa: BLE001
        _log("DLC refresh: " + traceback.format_exc().splitlines()[-1])
        return False


def _replace_scan_entry(enumerator) -> None:
    """At the compat pass: the native scan's (corrupt-flagged) entry for our folder is replaced by a complete one, so
    the pass installs it. (Dropping it instead hid his save from the menu, 2026-10-06: he never got registered.) The
    pass runs before Wilhelm is registered, and the engine mounts DLC audio per registered package definition, so this
    install maps none of his packs: install_now runs again once he is registered (package.py). With the mod off, or
    his files being removed, the entry is replaced all the same (its files: whatever is still there) and maps nothing:
    no PackageDef of his is registered. In place, same length (a reassigned array of another length = garbage entry =
    "Patch Required", the Zane mod's lesson)."""
    try:
        arr = enumerator.NamedDLCCompatibilityBundles
        for i in range(len(arr)):
            b = arr[i]
            try:
                name = str(b.NameInfo.ContentName).lower()
            except Exception:  # noqa: BLE001
                continue
            if name != DLC_NAME:
                continue
            was_corrupt = bool(b.bIsCorrupt)          # read before the write: b points into the array
            arr[i] = make_bundle(b)
            _state["via"] = "compat pass"
            _state["scan_listed"] = True
            _state["compat_entry"] = True
            _log(f"compat pass: our folder's entry replaced (was corrupt-flagged {was_corrupt}; "
                 f"{'his audio maps once he is registered' if on_disk() else 'his files are not there: maps nothing'})")
            break
        else:
            # a first launch: the startup scan found no folder of ours, but setup built his packs at import (they take
            # under a second): our entry goes on the end, in place (the Zane mod's append), so the pass installs it as
            # on a launch that found it. Only while the mod is on (setup.want_compat_entry).
            if _state.get("want_entry") and on_disk():
                template = _find_named([arr[i] for i in range(len(arr))], "tulip")
                arr.append(make_bundle(template))
                _state["via"] = "compat pass (appended)"
                _state["compat_entry"] = True
                _log("compat pass: our folder was not in the startup scan; its entry appended (his packs were built at import)")
    except Exception:  # noqa: BLE001
        _log("compat pass: " + traceback.format_exc().splitlines()[-1])


def listed_by_scan() -> bool:
    """BL2's startup DLC scan listed our folder (its compat pass has not run yet): it will install that entry, so a
    removal waits for the pass (setup.py)."""
    for cls in ("DownloadableContentEnumerator", "DevelopmentDownloadableContentEnumerator"):
        try:
            for e in unrealsdk.find_all(cls):
                if "Default__" in e._path_name():
                    continue
                if _find_named(list(e.NamedDLCCompatibilityBundles), DLC_NAME) is not None:
                    return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _after_pass() -> None:
    _state["compat_pass_done"] = True
    if _state.pop("compat_entry", False) and on_disk():
        _state["compat_installed"] = True        # a real compat pass installed our folder this launch
        _state["compat_passes"] = _state.get("compat_passes", 0) + 1
    try:
        from . import setup
        setup.after_compat_pass()
    except Exception:  # noqa: BLE001
        _log("after the compat pass: " + traceback.format_exc().splitlines()[-1])


@hook("Engine.DownloadableContentEnumerator:InstallAllDLC", Type.PRE)
def _on_install_all(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _replace_scan_entry(obj)


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.PRE)
def _on_install_all_dev(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _replace_scan_entry(obj)


@hook("Engine.DownloadableContentEnumerator:InstallAllDLC", Type.POST)
def _after_install_all(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _after_pass()


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.POST)
def _after_install_all_dev(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _after_pass()


ALWAYS_ON_HOOKS = (_on_install_all, _on_install_all_dev, _after_install_all, _after_install_all_dev)


def enable_always_on() -> None:
    """At import, whether the mod is on or off (never in HOOKS: mods_base would turn them off with the mod)."""
    for h in ALWAYS_ON_HOOKS:
        try:
            h.enable()
        except Exception:  # noqa: BLE001
            _log("always-on hook: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- his banks on his events (dlcbundle.bind)
def event_kinds() -> dict:
    """Wwise event id -> 'SFX' | 'Voice', from the shipped packs."""
    if _state["kinds"] is None:
        kinds = {}
        for lang_dir, suffix in (("", "SFX"), ("English(US)", "Voice")):
            path = os.path.join(COMPAT_DIR, "Audio", lang_dir, f"Audio_Banks_{DLC_NAME}.pck")
            if not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as fh:
                    bank = Bank(Pck(fh.read()).bank(fnv1_32(f"{BANK_BASE}_{suffix}")))
                for kind, oid, _ in bank.objects:
                    if kind == 4:
                        kinds[oid] = suffix
            except Exception:  # noqa: BLE001
                _log(f"could not read {path}: " + traceback.format_exc().splitlines()[-1])
        _state["kinds"] = kinds
    return _state["kinds"]


def bank_object(suffix: str):
    try:
        return unrealsdk.find_object("AkBank", f"Transient.{BANK_BASE}_{suffix}")
    except Exception:  # noqa: BLE001
        return None


def bind(why: str) -> dict:
    """Every event of his banks -> RequiredBank = the engine's bank object; a full sweep once, then by path."""
    kinds = event_kinds()
    counts = {"SFX": 0, "Voice": 0, "kept": 0, "no bank": 0}
    if not kinds:
        return counts
    banks = {s: bank_object(s) for s in ("SFX", "Voice")}
    if _state["events"] is None:
        events = list(unrealsdk.find_all("AkEvent"))
    else:
        events = []
        for path in _state["events"]:
            try:
                events.append(unrealsdk.find_object("AkEvent", path))
            except ValueError:
                pass
    found = []
    for ev in events:
        try:
            kind = kinds.get(int(ev.ShortId) & 0xFFFFFFFF)
            if kind is None:
                continue
            found.append(ev._path_name())
            bank = banks[kind]
            if bank is None:
                counts["no bank"] += 1
                continue
            if ev.RequiredBank is not None and ev.RequiredBank._path_name() == bank._path_name():
                counts["kept"] += 1
                continue
            ev.RequiredBank = bank
            counts[kind] += 1
        except Exception:  # noqa: BLE001
            continue
    if _state["events"] is None:
        _state["events"] = found
    if all(b is not None for b in banks.values()) and found:
        from . import character
        _state["bound_epoch"] = character.map_epoch()
    if counts["SFX"] or counts["Voice"] or "bind" not in _state["logged"]:
        _state["logged"].add("bind")
        _log(f"banks bound ({why}): {counts}; {len(found)} of his {len(kinds)} events resident; bank objects "
             f"{[b._path_name() if b is not None else None for b in banks.values()]}")
    return counts


def bind_once(why: str) -> None:
    """bind(), once per map: Saint's spawn / exit sounds and the voice upgrade called bind() each time, a find_object
    per event of his (2026-10-11 audit). The level start's own bind (package.py) counts."""
    from . import character
    if _state.get("bound_epoch") == character.map_epoch():
        return
    bind(why)


def mapped() -> dict:
    """The engine's own answer: where it would open his packs from ('' = not mapped)."""
    out = {}
    manager = _live("WillowDownloadableContentManager")
    for name in (f"Audio_Banks_{DLC_NAME}", f"Audio_Streaming_{DLC_NAME}"):
        try:
            out[name] = str(manager.GetDLCAudioPackageBasePath(AudioPackageFile=name, Path=""))
        except Exception as e:  # noqa: BLE001
            out[name] = f"? {e}"
    return out


def status() -> str:
    return (f"folder {'present' if on_disk() else 'MISSING'}, installed {_state['installed']} ({_state['via']}), "
            f"mapped {mapped()}, pack open in the engine {mounted()}, "
            f"banks SFX {bank_object('SFX') is not None} Voice {bank_object('Voice') is not None}, "
            f"{len(event_kinds())} event ids in his packs")


HOOKS = []          # the compat pass hooks are ALWAYS_ON_HOOKS (active with the mod off too)
