"""
The release's first launch and the `enforcer setup` console command, around the builder (assets.py, which only builds).

At import (startup(), before build_mod registers him): a pending `enforcer setup remove` is finished; then, when the
release's manifest is there and a file is missing or stale, the build starts in a background thread. The roster check
(character.files_ready -> files_ready_this_launch) is answered before that, so a launch that has to build keeps him off
the roster, and the game thread's tick (poll(), from body._tick) prints the build's lines and, when it is done, says what
the player has to do. Today that is a restart for files that did not exist when the game started (the engine lists its
package files once, at startup); the no-restart first launch will replace on_built() and files_ready_this_launch(), not
the builder.

    enforcer setup status | path <TPS folder> | build | remove        (`enforcer setup where` for the lookup details)

A dev install (tools/install.py; no assets/assets_manifest.json in the mod folder) builds nothing: the files are the
developer's.
"""
import traceback

from . import assets, diag

RESTART_TEXT = "Wilhelm's files are ready. Restart Borderlands 2 to play the Enforcer."
_state = {"startup": "", "built": None, "shown": False, "ready_at_start": None}


def _log(msg: str) -> None:
    diag.always(f"setup: {msg}")


def startup() -> str:
    """At import. Returns a one-line note (also logged)."""
    try:
        note = assets.finish_removal()
        if note is not None:
            _state["startup"] = note
        elif not assets.has_manifest():
            _state["startup"] = "development install (no assets manifest): files from tools/install.py"
        else:
            ok, todo = assets.plan()
            _state["ready_at_start"] = not [e for e in todo if e.get("needed")]
            if not todo:
                _state["startup"] = f"all {len(ok)} game files present"
            elif assets.find_tps() is None:
                _state["startup"] = ("Borderlands: The Pre-Sequel was not found, so Wilhelm's files cannot be built. Install it, "
                                     "or tell the mod where it is: enforcer setup path <folder>")
            else:
                assets.start_background(on_done=_built)
                _state["startup"] = f"building {len(todo)} of {len(ok) + len(todo)} game files in the background"
    except Exception:  # noqa: BLE001
        _state["startup"] = "setup failed: " + traceback.format_exc().splitlines()[-1]
    _log(_state["startup"])
    return _state["startup"]


def _built(result: dict) -> None:
    """From the build thread: kept for poll() on the game thread."""
    _state["built"] = result
    _state["shown"] = False


def files_ready_this_launch() -> bool | None:
    """His roster files are usable this launch: present and current, and none of them made after the game started (its
    package list is from startup). None: a dev install, the caller checks the files itself."""
    ready = assets.needed_ready()
    if ready is None:
        return None
    if not ready:
        return False
    res = _state["built"] or assets.last_result()
    needed = {e["path"] for e in assets.manifest()["targets"] if e.get("needed")}
    return not any(p in needed for p in res.get("created", []))


def poll() -> None:
    """Game thread, every frame: the build's log lines, then once what the result means for the player."""
    lines = assets.take_lines()
    for line in lines:
        _log(line)
    res = _state["built"]
    if res is None or _state["shown"]:
        return
    _state["shown"] = True
    on_built(res)


def on_built(res: dict) -> None:
    failed = assets.needed_failures(res)
    if failed:
        why = dict(res.get("failed", []) + res.get("skipped", []))
        msg = (f"{len(failed)} of Wilhelm's files could not be built from your Pre-Sequel files ({failed[0].rsplit('/', 1)[-1]}: "
               f"{why.get(failed[0], '?')}). Console: enforcer setup status.")
        _log(msg)
        _dialog(msg)
    elif res.get("failed") or res.get("skipped"):
        n = len(res.get("failed", [])) + len(res.get("skipped", []))
        _log(f"{n} cosmetic file(s) could not be built (heads / skins are left out): enforcer setup status")
    if not failed and res.get("built") and not _state["ready_at_start"]:
        _log(RESTART_TEXT)
        _dialog(RESTART_TEXT)


def _dialog(message: str) -> None:
    try:
        from mods_base import get_pc
        get_pc().GFxUIManager.ShowTrainingDialog(Message=message, Title="Enforcer", PauseDuration=0.0, StatusMenuTab=0,
                                                 bNoPause=True)
    except Exception:  # noqa: BLE001  no menu yet: the log has it
        pass


def status() -> str:
    return f"{assets.status_text()} (at startup: {_state['startup']})"


def command(words: list) -> None:
    what = words[0].lower() if words else "status"
    if what == "status":
        _log(status())
    elif what == "where":
        _log(f"game {assets.GAME_ROOT}; TPS {assets.find_tps()}; Steam libraries {assets._steam_libraries()}; "
             f"Epic {assets._epic_installs()[:5]}; GOG {assets._gog_installs()[:5]}")
    elif what == "path" and len(words) > 1:
        _log(assets.set_tps_path(" ".join(words[1:])))
    elif what == "build":
        assets.clear_removal()
        if not assets.has_manifest():
            _log("development install (no assets manifest): python tools/install.py")
            return
        _state["ready_at_start"] = _state["ready_at_start"] and bool(assets.needed_ready())
        if assets.start_background(on_done=_built):
            _log("building in the background; enforcer setup status shows how far it is")
        else:
            _log("a build is already running")
    elif what == "remove":
        _log(assets.remove()["text"])
    else:
        _log("enforcer setup status | path <Pre-Sequel folder> | build | remove | where")
