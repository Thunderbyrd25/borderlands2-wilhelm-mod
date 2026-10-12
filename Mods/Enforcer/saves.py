"""
Wilhelm's saves while the mod is off: parked out of SaveData so BL2 never lists them as "!Unloadable!" and the main
menu's default load never shows "Unloadable Save Data" (savepark.py has the file side, the folder and the rules).

When (all on the game thread; nothing here blocks or re-sends a game call -- the 2026-10-12 freeze came from a
FinishSaveGameLoad PRE that did):
- the mod turned off in MODS (on_disable): every save of his parked, except the one being played in a level (the game
  writes it at save-quit): that one waits for the next main menu (the menu-start hook below) or the next import.
- a launch with the mod off (after_import): whatever is left, and what Steam Cloud brought back.
- the mod on: at import when his files are there (they are what a load of his save needs), else when setup.py has
  activated a build (after_activation); a mod turned on in MODS with the files there (a dev install) at once.
- the main menu's default save: ALWAYS_ON hooks (on with the mod off too) on ConditionalLoadDefaultSaveGame (PRE: it
  reads profile setting 116 right after) point 116 at another character's save, through the game's own
  SetProfileSettingInt + SetNeedsProfileWrite (what WriteLastSavedId does), so the game's next profile write keeps it;
  after a restore, his save is made the default again the same way.

    enforcer saves status | park | restore
"""
import os
import time
import traceback

from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import diag, savepark

_state = {"mod_on": None, "deferred": False}


def _log(msg: str) -> None:
    diag.always(f"saves: {msg}")


def _pc():
    try:
        from mods_base import get_pc
        return get_pc()
    except Exception:  # noqa: BLE001
        return None


def _player_dir() -> str:
    """SaveData/<id> of the player: the folder the game last loaded a save from, else the newest profile.bin's."""
    try:
        from . import character
        path = str(character._globals().GetWillowSaveGameManager().LastLoadedFilePath)
        if path and path != "None":
            d = os.path.dirname(os.path.abspath(path))
            if os.path.isdir(d):
                return d
    except Exception:  # noqa: BLE001
        pass
    best = None
    for d in savepark.steam_dirs():
        p = os.path.join(d, "profile.bin")
        if os.path.isfile(p) and (best is None or os.path.getmtime(p) > best[0]):
            best = (os.path.getmtime(p), d)
    return best[1] if best else ""


def _in_use() -> set:
    """The save file the game will write again: his, while he is being played in a level (save-quit writes it). At the
    main menu nothing is written (WillowPlayerController.SaveGame needs a player pawn)."""
    pc = _pc()
    if pc is None:
        return set()
    try:
        from . import character, setup
        if setup.at_main_menu() or not character.is_wilhelm(pc):
            return set()
    except Exception:  # noqa: BLE001
        pass
    names = set()
    try:
        name = str(pc.SaveGameName)
        if name and name != "None":
            names.add(os.path.basename(name.replace("/", "\\")))
    except Exception:  # noqa: BLE001
        pass
    try:
        save = pc.GetCachedSaveGame()
        if save is not None and int(save.SaveGameId) >= 0:
            names.add(savepark.save_name(int(save.SaveGameId)))
    except Exception:  # noqa: BLE001
        pass
    if not names:
        names.add("*")               # he is played but his file is unknown: park nothing of his now
    return names


def _profile_id(pc):
    try:
        return int(pc.GetProfileSettingInt(savepark.savecodec.LAST_SAVED_ID, False))
    except Exception:  # noqa: BLE001
        return None


def _set_profile_id(pc, file_id: int) -> bool:
    """WriteLastSavedId's own two calls, with our id: the profile is written by the game later, with this in it."""
    try:
        pc.SetProfileSettingInt(savepark.savecodec.LAST_SAVED_ID, file_id, False)
        pc.SetNeedsProfileWrite(True)
        return _profile_id(pc) == file_id
    except Exception:  # noqa: BLE001
        _log("setting the default save failed: " + traceback.format_exc().splitlines()[-1])
        return False


def _fix_default(pc, why: str) -> None:
    """Setting 116 off a parked save of his (mod off), or back onto his (mod on, after a restore)."""
    if pc is None:
        return
    d = _player_dir()
    cur = _profile_id(pc)
    if not d or cur is None:
        return
    try:
        if _state["mod_on"]:
            was = savepark.default_to_restore(d, cur)
            if was is not None and _his_files_ready() and _set_profile_id(pc, was):
                savepark.default_restored(d)
                _log(f"default save back to his {savepark.save_name(was)} ({why})")
            return
        new = savepark.default_needs_change(d, cur)
        if new is not None and _set_profile_id(pc, new):
            _log(f"default save {savepark.save_name(cur)} is parked: {savepark.save_name(new)} instead ({why})")
    except Exception:  # noqa: BLE001
        _log("default save: " + traceback.format_exc().splitlines()[-1])


def _his_files_ready() -> bool:
    try:
        from . import setup
        return setup.files_ready_this_launch() in (True, None)
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- park / restore
def park_all(why: str) -> list:
    lines = []
    skip = _in_use()
    _state["deferred"] = False
    for d in savepark.steam_dirs():
        try:
            if "*" in skip:
                his = [os.path.basename(p) for p, i, _e in savepark.scan(d) if savepark.his(i)]
                lines += savepark.park(d, skip=his, why=why)
            else:
                lines += savepark.park(d, skip=skip, why=why)
            if savepark.manifest(d)["deferred"]:
                _state["deferred"] = True
        except Exception:  # noqa: BLE001
            lines.append(f"{d}: " + traceback.format_exc().splitlines()[-1])
    for x in lines:
        _log(x)
    _fix_default(_pc(), why)
    return lines


def restore_all(why: str) -> list:
    lines = []
    for d in savepark.steam_dirs():
        try:
            if savepark.manifest(d)["parked"]:
                lines += savepark.restore(d, why=why)
        except Exception:  # noqa: BLE001
            lines.append(f"{d}: " + traceback.format_exc().splitlines()[-1])
    for x in lines:
        _log(x)
    _fix_default(_pc(), why)
    return lines


def _anything_parked() -> bool:
    try:
        return any(savepark.manifest(d)["parked"] for d in savepark.steam_dirs()
                   if os.path.isfile(os.path.join(savepark.park_dir(d), "manifest.json")))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- the mod's switches
def on_enable(importing: bool) -> None:
    """__init__._on_enable, after setup.on_enable: his files there -> his saves back now; else after the activation."""
    _state["mod_on"] = True
    try:
        if not _anything_parked():
            return
        if _his_files_ready():
            restore_all("import" if importing else "mod enabled")
        else:
            _log("his saves stay parked until his files are built and he is on the roster")
    except Exception:  # noqa: BLE001
        _log("restore: " + traceback.format_exc().splitlines()[-1])


def after_activation() -> None:
    """setup.py: his files were built and he was activated this launch (at the main menu)."""
    try:
        if _state["mod_on"] and _anything_parked():
            restore_all("his files are built")
    except Exception:  # noqa: BLE001
        _log("restore after the activation: " + traceback.format_exc().splitlines()[-1])


def on_disable(automated: bool) -> None:
    """__init__._on_disable. A mod reload (mods_base's deregister) parks nothing: it is on again a moment later."""
    if automated:
        return
    _state["mod_on"] = False
    try:
        park_all("mod disabled")
    except Exception:  # noqa: BLE001
        _log("park: " + traceback.format_exc().splitlines()[-1])


def after_import(enabled: bool) -> None:
    """At import, after build_mod: a launch with the mod off parks what is in SaveData (left over, or put back by
    Steam Cloud before the game started), before the main menu's default load (15 s and more later)."""
    _state["mod_on"] = bool(enabled)
    if enabled:
        return
    try:
        t = time.perf_counter()
        lines = park_all("mod off at launch")
        if lines:
            _log(f"parking at import took {1000 * (time.perf_counter() - t):.0f} ms")
    except Exception:  # noqa: BLE001
        _log("park at import: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- always-on hooks (the mod off too)
@hook("WillowGame.WillowPlayerController:ConditionalLoadDefaultSaveGame", Type.PRE)
def _before_default_load(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Reads setting 116 next: point it at a save that loads. Only profile settings change; the call runs as it is."""
    try:
        _fix_default(obj, "main menu default load")
    except Exception:  # noqa: BLE001
        _log("default load: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.FrontendGFxMovie:Start", Type.POST, hook_identifier="enforcer_saves_menu")
def _at_menu(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Back at the main menu (the save-quit has written his save): a park that waited for it, with the mod off."""
    if not _state["deferred"] or _state["mod_on"]:
        return
    try:
        park_all("back at the main menu")
    except Exception:  # noqa: BLE001
        _log("park at the main menu: " + traceback.format_exc().splitlines()[-1])


ALWAYS_ON_HOOKS = (_before_default_load, _at_menu)


def enable_always_on() -> None:
    for h in ALWAYS_ON_HOOKS:
        try:
            h.enable()
        except Exception:  # noqa: BLE001
            _log("always-on hook: " + traceback.format_exc().splitlines()[-1])


# ---------------------------------------------------------------- console
def command(words: list) -> None:
    what = words[0].lower() if words else "status"
    try:
        if what == "status":
            for x in savepark.status_lines():
                _log(x)
        elif what == "park":
            if not park_all("enforcer saves park"):
                _log("nothing of his to park")
            if _state["mod_on"]:
                _log("the mod is on: `enforcer saves restore` (or turning the mod off and on) brings them back")
        elif what == "restore":
            if not restore_all("enforcer saves restore"):
                _log("nothing parked")
            if not _state["mod_on"]:
                _log("the mod is off: his saves list as Unloadable until it is on (the next launch parks them again)")
        else:
            _log("enforcer saves status | park | restore")
    except Exception:  # noqa: BLE001
        _log("failed: " + traceback.format_exc())
