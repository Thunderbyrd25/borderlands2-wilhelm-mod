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
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character, languages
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
    """Every pack (each language folder's too: the engine takes the _Voice bank from the folder of the game's
    language, so a French game needs Audio\\French(France)\\... listed, as a real DLC lists every language it ships),
    the version stamp, the ini, and his skill text's localization files (languages.py: the bundle has to list them, or
    the engine never reads them, the Jack mod's subtitles 2026-09-29), in the engine's own spelling (backslashes,
    relative)."""
    out = []
    for d, _, files in os.walk(COMPAT_DIR):
        rel = os.path.relpath(d, COMPAT_DIR)
        if rel.split(os.sep)[0] in ("Content", "Localization"):
            continue
        for f in sorted(files):
            if f.endswith((".pck", ".bin", ".ini")):
                out.append(f if rel == "." else os.path.join(rel, f).replace("/", "\\"))
    return out + languages.localization_files(COMPAT_DIR)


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
        before = dlc_mapped()
        result = manager.InstallNamedDLC(NamedDLCBundle=bundle)
        _state.update(installed=True, via=f"InstallNamedDLC at {where}")
        try:
            res = str(result[0] if isinstance(result, tuple) else result)
        except Exception:  # noqa: BLE001
            res = "?"
        m = mounted() if character.registered() else None
        _log(f"InstallNamedDLC('{DLC_NAME}') -> {res} at {where}; {len(content_files())} files; mapped: {mapped()}; "
             f"pack open in the engine: {m}; other DLCs: {_mapped_change(before, dlc_mapped())}")
        return True
    except Exception:  # noqa: BLE001
        _log("InstallNamedDLC failed: " + traceback.format_exc().splitlines()[-1])
        return False


def install_batch(where: str) -> bool | None:
    """His packs opened with him registered, our bundle alone: DownloadableContentManager.InstallDLCs with our entry in
    the compatibility list and the other lists empty. Read from Borderlands2.exe (2026-10-13): Willow's InstallDLCs
    (0xf879b0) installs only the bundles it is given (nothing cleared, no ClearDLC), then the pass's finish (0xf86170)
    opens the packs of every REGISTERED package definition not open yet (0xf79cd0 skips open ones, never closes one).
    It opens his only after a DLC pass has installed our folder this launch (16:01 / 16:13 / 2026-10-13 09:41: True;
    without a pass, 16:23: not even mapped; the named list instead, 2026-10-13 10:09: not mapped either), hence the
    scoped pass first (request_compat_pass). Returns mounted() afterwards."""
    if not on_disk():
        return None
    manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
    if manager is None:
        _log(f"no DLC manager at {where}")
        return None
    try:
        enumerator = _live("DownloadableContentEnumerator") or _live("DevelopmentDownloadableContentEnumerator")
        template = _find_named(list(enumerator.NamedDLCCompatibilityBundles), "tulip") if enumerator else None
        if character.registered():
            _state["batch_after_late"] = True      # needs_registered_install: tried once per launch
        before = dlc_mapped()
        manager.InstallDLCs(DLCBundles=[], NamedDLCCompatibilityBundles=[make_bundle(template)], NamedDLCBundles=[],
                            OldCompatibilityBundles=[])
        _state.update(installed=True, via=f"InstallDLCs at {where}")
        _state["batches"] = _state.get("batches", 0) + 1
        m = mounted()
        _log(f"InstallDLCs (our bundle alone) at {where}: mapped {mapped()}; pack open in the engine: {m}; "
             f"other DLCs: {_mapped_change(before, dlc_mapped())}")
        return m
    except Exception:  # noqa: BLE001
        _log("InstallDLCs failed: " + traceback.format_exc().splitlines()[-1])
        return None


def install_direct(where: str) -> bool | None:
    """Files built mid-session, him registered, no DLC pass of any kind (2026-10-13: every rescan, full or scoped with
    its InstallAllDLC blocked, took Mercenary Day's NPC dialogue; the named-list InstallDLCs alone left Allium alone
    but did not even map his path). Step 1: InstallNamedDLC, the call every launch makes at the main menu, which maps
    his path mid-session without a pass (2026-10-12 15:50: mapped True). Step 2: InstallDLCs with our entry in the
    compatibility list, the call that opened his packs after every pass (09:41, 10:18: True): the exe's finish (0xf86170)
    opens the packs of every registered package definition that are mapped and not open yet. Step 3, if still shut:
    InstallDLCs with every list empty (nothing installed, the finish only). Each step logs his mapping, whether his pack
    is open, and the other DLCs' mapping before vs after. Returns mounted()."""
    if not on_disk():
        return None
    manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
    if manager is None:
        _log(f"no DLC manager at {where}")
        return None
    enumerator = _live("DownloadableContentEnumerator") or _live("DevelopmentDownloadableContentEnumerator")
    try:
        template = _find_named(list(enumerator.NamedDLCCompatibilityBundles), "tulip") if enumerator else None
    except Exception:  # noqa: BLE001
        template = None
    _state["batch_after_late"] = True
    m = None
    steps = (
        ("InstallNamedDLC", lambda: manager.InstallNamedDLC(NamedDLCBundle=make_bundle(template))),
        ("InstallDLCs (our entry, compatibility list)",
         lambda: manager.InstallDLCs(DLCBundles=[], NamedDLCCompatibilityBundles=[make_bundle(template)],
                                     NamedDLCBundles=[], OldCompatibilityBundles=[])),
        ("InstallDLCs (all lists empty: the finish only)",
         lambda: manager.InstallDLCs(DLCBundles=[], NamedDLCCompatibilityBundles=[], NamedDLCBundles=[],
                                     OldCompatibilityBundles=[])),
    )
    for n, (label, call) in enumerate(steps, 1):
        if n == 3 and m is True:
            break
        try:
            before = dlc_mapped()
            call()
            _state.update(installed=True, via=f"{label} at {where}")
            if n > 1:
                _state["batches"] = _state.get("batches", 0) + 1
            m = mounted()
            _log(f"direct install step {n}, {label}, at {where}: mapped {mapped()}; pack open in the engine: {m}; "
                 f"other DLCs: {_mapped_change(before, dlc_mapped())}; {wwise_pools_line()}")
        except Exception:  # noqa: BLE001
            _log(f"direct install step {n} ({label}) failed: " + traceback.format_exc().splitlines()[-1])
    return m


def needs_registered_install() -> bool:
    """A DLC pass installed our folder this launch, he is registered, and his pack is still not open: the pass ran
    before his package definition was registered (a late Tulip install, 2026-10-13: Gaige's objects missing at import;
    register_package_def should prevent it) or did not mount it anyway. The batch install with him registered is what
    opens it (measured 2026-10-12 16:13: pass unregistered -> registration -> InstallDLCs -> open True). package.py
    runs it before his package loads (its banks are made from the packs open then). Once a launch. A normal launch
    has the pack open by the main menu (16:45, 17:18) and never gets here."""
    if _state.get("batch_after_late") or not on_disk() or not compat_installed():
        return False
    return character.registered() and mounted() is not True


def compat_installed() -> bool:
    """A DLC pass has installed our folder, with his packs, this launch: BL2's own (startup) or the scoped one the
    mod asks for (request_compat_pass)."""
    return bool(_state.get("compat_installed"))


OWN_PASS_TIMEOUT = 30.0


def _own_pass_pending() -> bool:
    t = _state.get("own_pass_at")
    if t is None:
        return False
    if time.perf_counter() - t > OWN_PASS_TIMEOUT:
        _state["own_pass_at"] = None
        _log("scoped DLC pass: no InstallAllDLC within 30 s; a later pass is BL2's own again")
        return False
    return True


def request_compat_pass(why: str) -> bool:
    """A DLC pass for OUR folder only, mid-session. DownloadableContentManager.RefreshDLC (decompiled): FindDLC scans
    the folders -> RefreshDLCComplete (bDlcEnumOutstanding = false) -> enumerator.InstallAllDLC -> TriggerRefreshComplete
    (Willow's: the refresh-complete delegates once CurrentInstallState is back to 0). For this refresh the always-on
    InstallAllDLC PRE hook installs our entry alone (InstallDLCs, compatibility list: the pass's own call, at the pass's
    own moment) and Blocks InstallAllDLC, whose whole script is that InstallDLCs call over the scan's lists: no other DLC
    is re-installed and no other mod's InstallAllDLC POST hook runs (2026-10-13: the full re-install of every DLC took
    Mercenary Day's dialogue). Asynchronous: compat_installed() turns True when it has run. False when the manager is
    busy (ask again)."""
    manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
    enumerator = _live("DownloadableContentEnumerator") or _live("DevelopmentDownloadableContentEnumerator")
    if manager is None or enumerator is None:
        _log(f"scoped DLC pass ({why}): no manager / enumerator")
        return False
    try:
        enumerator.SetNeedsRefresh(True)
        _state["own_pass_at"] = time.perf_counter()
        started = bool(manager.RefreshDLC(True, False))
        if not started:
            _state["own_pass_at"] = None
        _log(f"scoped DLC pass asked for ({why}): {'started' if started else 'the manager is busy'}")
        return started
    except Exception:  # noqa: BLE001
        _state["own_pass_at"] = None
        _log("scoped DLC pass: " + traceback.format_exc().splitlines()[-1])
        return False


def _own_pass(enumerator):
    """PRE of InstallAllDLC for the refresh we asked for: our entry (scanned and cleaned, or appended) installed alone,
    the call itself blocked. Always Block: nothing else of this pass is ours to install."""
    _state["own_pass_at"] = None
    _state["pass_def"] = character.package_def_registered()
    _state["pass_n"] = _state.get("pass_n", 0) + 1
    _state["own_passes"] = _state.get("own_passes", 0) + 1
    _replace_scan_entry(enumerator)
    try:
        arr = enumerator.NamedDLCCompatibilityBundles
        entry = None
        for i in range(len(arr)):
            try:
                if str(arr[i].NameInfo.ContentName).lower() == DLC_NAME:
                    entry = arr[i]
                    break
            except Exception:  # noqa: BLE001
                continue
        manager = _live("WillowDownloadableContentManager") or _live("DownloadableContentManager")
        if entry is not None and manager is not None:
            before = dlc_mapped()
            manager.InstallDLCs(DLCBundles=[], NamedDLCCompatibilityBundles=[entry], NamedDLCBundles=[],
                                OldCompatibilityBundles=[])
            _log(f"scoped DLC pass {_state['pass_n']}: our entry installed alone ({len(arr)} entries in the scan list "
                 f"left alone, InstallAllDLC blocked); mapped {mapped()}; other DLCs: "
                 f"{_mapped_change(before, dlc_mapped())}")
        else:
            _state.pop("compat_entry", None)
            _log(f"scoped DLC pass {_state['pass_n']}: no entry of ours in the scan list (manager "
                 f"{manager is not None}): nothing installed, InstallAllDLC blocked")
    except Exception:  # noqa: BLE001
        _state.pop("compat_entry", None)
        _log("scoped DLC pass: " + traceback.format_exc().splitlines()[-1])
    _after_pass()                    # our POST hook does not run for a blocked call
    return Block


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
            # on a launch that found it. Only while the mod is on (setup.want_compat_entry), only in a pass over a real
            # scan (BL2's official compat DLC listed; a level-load pass has empty lists, 0/0/0: 2026-10-13 10:28 it
            # got our entry appended), and only while no pass has installed our folder yet this launch.
            if _state.get("want_entry") and on_disk() and len(arr) > 0 and not _state.get("compat_installed"):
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


def _gaige_resident() -> bool:
    return character._find("PlayerClassDefinition", character.GAIGE_CLASS) is not None


def _before_pass(enumerator) -> None:
    """PRE: whether his package definition is registered as this pass installs (it mounts his packs only then), and a
    line on the order (late Tulip installs, 2026-10-13)."""
    try:
        _state["pass_def"] = character.package_def_registered()
        _state["pass_n"] = _state.get("pass_n", 0) + 1
        _log(f"DLC install pass {_state['pass_n']} starts: Gaige's objects resident {_gaige_resident()}, his package "
             f"definition registered {_state['pass_def']}, Wilhelm registered {character.registered()}, lists "
             f"{len(enumerator.DLCBundles)}/{len(enumerator.NamedDLCCompatibilityBundles)}/"
             f"{len(enumerator.NamedDLCBundles)}")
    except Exception:  # noqa: BLE001
        _log("DLC install pass: " + traceback.format_exc().splitlines()[-1])
    _log_corrupt(enumerator, "before")
    _replace_scan_entry(enumerator)
    _log_corrupt(enumerator, "after our entry")


def _log_corrupt(enumerator, when: str) -> None:
    """Every DLC entry the scan flagged corrupt, by name (a player's "DLC corrupt" popup, 2026-11-01: the log showed our
    entry cleaned, so whose was it?). One line, only when there is one."""
    try:
        bad = []
        for field in ("DLCBundles", "NamedDLCCompatibilityBundles", "NamedDLCBundles"):
            arr = getattr(enumerator, field)
            for i in range(len(arr)):
                b = arr[i]
                try:
                    if not bool(b.bIsCorrupt):
                        continue
                    name = str(b.NameInfo.ContentName)
                except Exception:  # noqa: BLE001  a list whose struct has no such field
                    break
                try:
                    where = str(b.ContentPath)
                except Exception:  # noqa: BLE001
                    where = "?"
                bad.append(f"{field}: {name} ({where})")
        if bad:
            _log(f"corrupt-flagged DLC {when}: " + "; ".join(bad))
    except Exception:  # noqa: BLE001
        _log("corrupt-flagged DLC: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowGFxMoviePressStart:ShowCorruptDlcOkBox", Type.PRE)
def _corrupt_popup(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """BL2's "Corrupt File" popup is about to show: the line says when (the pass lines above say whose)."""
    _log("BL2's corrupt-DLC popup shows now (the corrupt-flagged DLC lines above name the entries)")


def _after_pass() -> None:
    _state["compat_pass_done"] = True
    if _state.pop("compat_entry", False) and on_disk():
        _state["compat_installed"] = True        # a real compat pass installed our folder this launch
        _state["compat_passes"] = _state.get("compat_passes", 0) + 1
        if _state.get("pass_def"):
            _state["registered_pass"] = True     # ...with his package definition registered: his packs mount
    try:
        _log(f"DLC install pass {_state.get('pass_n', '?')} done: Gaige's objects resident {_gaige_resident()}, "
             f"our folder installed {bool(_state.get('compat_installed'))} (his package definition registered then: "
             f"{_state.get('pass_def')})")
        character.after_dlc_pass()               # a late Tulip install: the earliest point with Gaige's objects
    except Exception:  # noqa: BLE001
        _log("after the DLC pass: " + traceback.format_exc().splitlines()[-1])
    try:
        from . import setup
        setup.after_compat_pass()
    except Exception:  # noqa: BLE001
        _log("after the compat pass: " + traceback.format_exc().splitlines()[-1])
    try:
        from . import customs
        customs.register_by_name("after a DLC pass")      # a pass may clear the cache's DLC entries: his again
    except Exception:  # noqa: BLE001
        _log("by-name registration after the pass: " + traceback.format_exc().splitlines()[-1])


@hook("Engine.DownloadableContentEnumerator:InstallAllDLC", Type.PRE)
def _on_install_all(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    if _own_pass_pending():
        return _own_pass(obj)
    _before_pass(obj)
    return None


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.PRE)
def _on_install_all_dev(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    if _own_pass_pending():
        return _own_pass(obj)
    _before_pass(obj)
    return None


@hook("Engine.DownloadableContentEnumerator:InstallAllDLC", Type.POST)
def _after_install_all(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _after_pass()


@hook("WillowGame.DevelopmentDownloadableContentEnumerator:InstallAllDLC", Type.POST)
def _after_install_all_dev(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _after_pass()


ALWAYS_ON_HOOKS = (_on_install_all, _on_install_all_dev, _after_install_all, _after_install_all_dev, _corrupt_popup)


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


# ---------------------------------------------------------------- every DLC's audio (`enforcer dlc`)
def _package_defs() -> list:
    out = []
    try:
        for d in unrealsdk.find_all("DownloadablePackageDefinition"):
            if "Default__" in d._path_name():
                continue
            out.append(d)
    except Exception:  # noqa: BLE001
        pass
    return out


def dlc_mapped() -> dict:
    """DLCName (lower) -> (Audio_Banks mapped, Audio_Streaming mapped), for every package definition in memory: the
    manager's own answer (GetDLCAudioPackageBasePath), a pure read. Taken before and after each install of ours."""
    out = {}
    manager = _live("WillowDownloadableContentManager")
    if manager is None:
        return out
    for d in _package_defs():
        try:
            name = str(d.DLCName).strip().lower()
        except Exception:  # noqa: BLE001
            continue
        if not name or name in out:
            continue
        row = []
        for kind in ("Banks", "Streaming"):
            try:
                r = manager.GetDLCAudioPackageBasePath(AudioPackageFile=f"Audio_{kind}_{name}", Path="")
                row.append(bool(r[0] if isinstance(r, tuple) else r))
            except Exception:  # noqa: BLE001
                row.append(None)
        out[name] = tuple(row)
    return out


def _mapped_change(before: dict, after: dict) -> str:
    lost = sorted(n for n, v in before.items() if any(v) and after.get(n) != v)
    gained = sorted(n for n, v in after.items() if before.get(n) != v and n not in lost)
    if not lost and not gained:
        return f"unchanged ({sum(1 for v in after.values() if all(v))} of {len(after)} mapped)"
    return f"CHANGED: lost {lost or '-'}, gained {gained or '-'}"


def _pck_files() -> dict:
    """lower DLC name -> [(relative path, file)] of its Audio_Banks/_Streaming packs (main + English(US)) on disk."""
    out = {}
    dlc_root = os.path.join(character.GAME_ROOT, "DLC")
    for d, _, files in os.walk(dlc_root):
        if os.path.basename(d) not in ("Audio", "English(US)"):
            continue
        for f in files:
            low = f.lower()
            for prefix in ("audio_banks_", "audio_streaming_"):
                if low.startswith(prefix) and low.endswith(".pck"):
                    out.setdefault(low[len(prefix):-4], []).append(
                        (os.path.relpath(os.path.join(d, f), dlc_root), os.path.join(d, f)))
    return out


# Wwise's memory pools, read from the game's memory (Borderlands2.exe, read 2026-10-13: AK::MemoryMgr keeps a table of
# MaxMemoryPools (128) slots of 0x4c bytes at [0x1ad3efc]; a slot is in use when its first dword is not 0, +0x44 =
# bytes used, +0x48 = bytes reserved, +0x1c = attributes; GetPoolStats 0x132b290 reads exactly these). Read with
# ReadProcessMemory on our own process, so a wrong address answers "unreadable" instead of crashing. The question it
# answers: is a pool full when Mercenary Day's banks load (DefaultPoolSizeMB 10 / LowerEngineDefaultPoolSizeMB 7 in
# WillowEngine.ini; a bank that does not fit fails with AK_InsufficientMemory, which 0xee94f0 retries once).
_AK_POOLS = 0x1AD3EFC
_AK_MAX_POOLS = 0x1AD3EF4
_EXE_BASE = 0x400000


def _read(addr: int, size: int) -> bytes | None:
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                          ctypes.POINTER(ctypes.c_size_t)]
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if not k32.ReadProcessMemory(k32.GetCurrentProcess(), ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            return None
        return buf.raw[:got.value] if got.value == size else None
    except Exception:  # noqa: BLE001
        return None


def wwise_pools() -> dict | None:
    """{'max': n, 'used_slots': n, 'pools': [(slot, used, reserved, attrs)]} or None when unreadable."""
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32")
        k32.GetModuleHandleW.restype = ctypes.c_void_p
        shift = int(k32.GetModuleHandleW(None)) - _EXE_BASE
        head = _read(_AK_MAX_POOLS + shift, 12)
        if head is None:
            return None
        max_pools, n_pools, table = struct.unpack("<III", head)
        if not (0 < max_pools <= 4096) or not table:
            return None
        raw = _read(table, max_pools * 0x4C)
        if raw is None:
            return None
        pools = []
        for i in range(max_pools):
            slot = raw[i * 0x4C:(i + 1) * 0x4C]
            if struct.unpack_from("<I", slot, 0)[0] == 0:
                continue
            used, reserved = struct.unpack_from("<II", slot, 0x44)
            pools.append((i, used, reserved, struct.unpack_from("<I", slot, 0x1C)[0]))
        return {"max": max_pools, "count": n_pools, "used_slots": len(pools), "pools": pools}
    except Exception:  # noqa: BLE001
        return None


def wwise_pools_line() -> str:
    w = wwise_pools()
    if w is None:
        return "Wwise pools: unreadable"
    big = sorted(w["pools"], key=lambda p: -p[2])[:6]
    full = [p for p in w["pools"] if p[2] and p[1] / p[2] >= 0.9]
    parts = [f"#{i} {u / 1048576:.2f}/{r / 1048576:.2f} MB ({100 * u / r if r else 0:.0f}%)" for i, u, r, _ in big]
    return (f"Wwise pools: {w['used_slots']} of {w['max']} slots in use; largest: {', '.join(parts)}; "
            f"at 90%+: {[f'#{i} {100 * u / r:.0f}%' for i, u, r, _ in full] or 'none'}")


def dlc_report() -> list:
    """`enforcer dlc`: for every DLC package definition, its packs mapped (the manager) and open (held by the game: an
    exclusive open fails), and what the mod did to BL2's DLC passes this launch."""
    rows = []
    mapped_now = dlc_mapped()
    files = _pck_files()
    bad = []
    for name in sorted(set(mapped_now) | set(files)):
        m = mapped_now.get(name)
        packs = files.get(name, [])
        opened = [(rel, held_open(full)) for rel, full in sorted(packs)]
        n_open = sum(1 for _, o in opened if o)
        shut = [rel for rel, o in opened if o is False]
        mtxt = "no package definition loaded" if m is None else f"mapped banks {m[0]}, streaming {m[1]}"
        rows.append(f"{name}: {mtxt}; packs open {n_open}/{len(opened)}" + (f"; NOT open: {shut}" if shut else ""))
        if m is not None and (shut or not all(m)) and packs:
            bad.append(name)
    rows.append(wwise_pools_line())
    rows.append(f"summary: {len(rows) - 1} DLC names; with a pack mapped-but-shut or unmapped: {bad or 'none'}. "
                f"This launch: BL2 DLC passes {_state.get('pass_n', 0)}, the mod's own installs: InstallNamedDLC "
                f"(via {_state.get('via')}), InstallDLCs {_state.get('batches', 0)}x, rescans asked by the mod "
                f"{_state.get('own_passes', 0)} (should be 0)")
    return rows


def status() -> str:
    return (f"folder {'present' if on_disk() else 'MISSING'}, installed {_state['installed']} ({_state['via']}), "
            f"mapped {mapped()}, pack open in the engine {mounted()}, "
            f"banks SFX {bank_object('SFX') is not None} Voice {bank_object('Voice') is not None}, "
            f"{len(event_kinds())} event ids in his packs")


HOOKS = []          # the compat pass hooks are ALWAYS_ON_HOOKS (active with the mod off too)
