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
            # only a SaveData/<id> folder counts: a bare or relative file name resolves against the game's own folder
            folder = os.path.basename(os.path.dirname(path.replace("/", "\\").rstrip("\\")))
            for d in savepark.steam_dirs():
                if os.path.basename(d).lower() == folder.lower():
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


def _fix_default(pc, why: str, default_load: bool = False) -> int | None:
    """Setting 116 (the main menu's default save):
    - mod off: off a parked save of his;
    - mod on and he is registered: back onto his save (after a restore, or after a launch that moved it off his save
      because his files were not ready); returns his id then;
    - mod on, the menu's default load (default_load) and he cannot be registered (his files are being built: an
      update or a first install): off his save for this launch (savepark.default_while_not_ready), so BL2 shows no
      "Unloadable Save Data"; setup.py's activation puts it back and loads his save (after_activation)."""
    if pc is None:
        return None
    d = _player_dir()
    cur = _profile_id(pc)
    if not d or cur is None:
        return None
    try:
        if _state["mod_on"]:
            if _his_registered(try_now=default_load):
                was = savepark.default_to_restore(d, cur)
                if was is None:
                    return None
                if _set_profile_id(pc, was):
                    savepark.default_restored(d)
                    _log(f"default save back to his {savepark.save_name(was)} ({why})")
                    return was
                _log(f"default save: setting it back to {savepark.save_name(was)} failed ({why})")
                return None
            if default_load:
                new = savepark.default_while_not_ready(d, cur)
                if new is not None and _set_profile_id(pc, new):
                    _log(f"default save {savepark.save_name(cur)} is his and his files are not ready (being built): "
                         f"{savepark.save_name(new)} for now; his save comes back when he is ready ({why})")
            return None
        new = savepark.default_needs_change(d, cur)
        if new is not None and _set_profile_id(pc, new):
            _log(f"default save {savepark.save_name(cur)} is parked: {savepark.save_name(new)} instead ({why})")
    except Exception:  # noqa: BLE001
        _log("default save: " + traceback.format_exc().splitlines()[-1])
    return None


def _his_registered(try_now: bool = False) -> bool:
    """He is on the roster with his package definition (a save of his loads). try_now: the menu's default load, the
    registration's own last chance (character.py's hook on the same call does the same; whichever runs first)."""
    try:
        from . import character
        if not character.registered() and try_now:
            character.safe_register(character.DEFAULT_SAVE_WHY)
        return bool(character.registered())
    except Exception:  # noqa: BLE001
        return False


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


def after_activation() -> str:
    """setup.py: his files were built and he was activated this launch (at the main menu). Parked saves come back; a
    default save the menu could not load (savepark.default_while_not_ready) is the default again and is loaded as the
    current character, the way the menu's own startup load does it (LoadGame by file name: BeginLoadGame ->
    OnLoadSaveGame -> FinishSaveGameLoad, stand-in refreshed; nothing blocked or re-sent). Returns "loaded" (his save
    is loading), "available" (the player picked another character meanwhile: his save is in Select Character) or ""."""
    if not _state["mod_on"]:
        return ""
    d = _player_dir()
    try:
        pending = savepark.pending_resume(d) if d else None     # before restore_all, which may set the default back
    except Exception:  # noqa: BLE001
        pending = None
    try:
        if _anything_parked():
            restore_all("his files are built")
    except Exception:  # noqa: BLE001
        _log("restore after the activation: " + traceback.format_exc().splitlines()[-1])
    try:
        return _resume(d, pending)
    except Exception:  # noqa: BLE001
        _log("loading his save again: " + traceback.format_exc().splitlines()[-1])
        return ""


def _resume(d: str, pending) -> str:
    pc = _pc()
    if pc is None or not d or pending is None:
        return ""
    was, replacement = pending
    name = savepark.save_name(was)
    if not savepark._find(d, name):
        _log(f"his save {name} is gone: the default stays where it is")
        savepark.default_restored(d)
        return ""
    cur_id = None
    try:
        from . import character
        mgr = character._globals().GetWillowSaveGameManager()
        cur = mgr.GetCachedPlayerSaveGame(pc.GetMyControllerId())
        cur_id = int(cur.SaveGameId) if cur is not None else None
    except Exception:  # noqa: BLE001
        pass
    if _fix_default(pc, "his files are built") is None and _profile_id(pc) != was:
        return ""
    if cur_id not in (None, 0, replacement):
        _log(f"his save {name} is the default again; not loaded now: the player chose save {cur_id:04X} meanwhile")
        return "available"
    res = pc.LoadGame(name, None, True)
    _log(f"his save {name} loads as the current character again ({res})")
    return "loaded"


def activation_failed(note: str) -> None:
    """setup.py: the activation failed: a default moved off his save stays on the other one (his would not load)."""
    try:
        d = _player_dir()
        pending = savepark.pending_resume(d) if d else None
        if pending is not None:
            _log(f"his activation failed ({note}): the default save stays {savepark.save_name(pending[1])} until a "
                 f"launch finds him ready (then {savepark.save_name(pending[0])} is the default again)")
    except Exception:  # noqa: BLE001
        pass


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
        _fix_default(obj, "main menu default load", default_load=True)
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
