"""
The release's player-side install and uninstall, around the builder (assets.py, which only builds), and the
`enforcer setup` console command. No restart (2026-10-12; design: the mod loads every package of his by full path, so
the engine's startup package list does not matter to him, only the order of what happens once the files exist).

Install (first launch, an update, or the mod turned on again):
- import: startup() only plans (before build_mod, so the roster check at registration has its answer); a build starts
  from on_enable() -- a mod that is off builds nothing. Nothing of his loads while the files are not ready
  (character.files_ready -> files_ready_this_launch; package.py's first frame and pawn-data hook wait).
- the build thread reports when the last file the roster needs is done (assets on_needed; the head / skin packages
  keep building, each is loaded by path when first worn); poll() on the game thread (PlayerTick, and the main menu's
  start) then activates him: at the main menu only (an install during startup linking crashes, and the menu is where a
  normal launch does all of this; built while in a game -> at the next main menu): the failures recorded while the
  files were missing are forgotten, he is registered, his DLC folder installed (audio mapped), GD_Wilhelm_UI and
  GD_Wilhelm_SF loaded, then his customizations, banks, art and class mods, as at a normal launch.
- fallback: anything of that missing afterwards (not registered, package not resident, audio not mapped) -> he leaves
  the roster again and the old "restart" dialog shows; the next launch finds the files at startup (the tested path).

Uninstall (the mod turned off in MODS; release installs only -- a dev install, no manifest, never loses its files):
- on_disable(): the build stopped, everything below DLC/Wilhelm deleted, contver.bin and Config/WillowDlc.ini first:
  BL2's startup DLC scan lists a folder only when it has contver.bin, and only a listed folder of ours can come back
  as "Corrupt File" while the mod is off. What the game holds open (loaded packages, mapped packs) stays until the
  next launch, whose import deletes it before anything opens it (after_import). Saves are never touched.
- a launch with the mod off (turned off in MODS, or in its settings file / a mod profile outside the game) deletes
  what is left; if the scan listed our folder anyway, after its compat pass (audio.py's always-on hooks replace the
  scan's corrupt-flagged entry, then call after_compat_pass) or, at the latest, a few minutes in.
- on again: on_enable() clears the marker and rebuilds; activation as above.

    enforcer setup status | path <TPS folder> | build | check | remove   (`where`: the lookup; `check`: the TPS files)
"""
import os
import sys
import threading
import time
import traceback

from . import assets, diag, pace

RESTART_TEXT = "Wilhelm's files are ready. Restart Borderlands 2 to play the Enforcer."
READY_TEXT = "Wilhelm's files are built: the Enforcer is ready to play."
MENU_TEXT = "Wilhelm's files are built. He joins the character select when you return to the main menu."
REMOVED_TEXT = ("The Enforcer is off: Wilhelm's game files were removed. His saves are kept outside the save folder "
                "(My Games/Borderlands 2/WillowGame/EnforcerParkedSaves) and come back when you turn the mod on again.")
PURGE_FALLBACK_S = 300.0       # a removal waiting for the compat pass runs anyway after this long
# The build's share of each rendered frame (pace.py: the worker runs only inside it, so the game thread never waits
# for the GIL). Measured offline (scratchpad pacetest.py): a 60-hook frame went from 18 ms median / 142 ms p95 with the
# free-running thread to 0.04 ms; the pump blocks the budget plus at most a few ms of checkpoint overshoot. The main
# menu (and the screens before it) gets more: the roster's files are built there, and its frames are cheap.
# 2026-10-12: 8 ms -> 25 ms (the user: "can we speed it up"; the heads and skins are now built before he is ready). The
# install runs at the static main menu, which then draws at about 30 fps; the build's CPU (about 45 s of pure-Python
# LZO, 343 MB inflated, cached across files already) takes about 60 s instead of about 95 s.
MENU_BUDGET = 0.025
GAME_BUDGET = 0.002
_state = {"startup": "", "built": None, "shown": False, "ready_at_start": None, "needed": None, "needed_handled": False,
          "activation": None, "activated": False, "told_menu": False, "purge": None, "remove_when_stopped": False,
          "pumping": False, "menu_at": 0.0, "menu": False, "build_t0": 0.0}


def _log(msg: str) -> None:
    diag.always(f"setup: {msg}")


def _dev() -> bool:
    """A dev install (tools/install.py; no assets/assets_manifest.json in the mod folder) builds and removes nothing:
    the files are the developer's."""
    return not assets.has_manifest()


def _needed_todo() -> list:
    return [e for e in assets.plan()[1] if e.get("needed")]


def startup() -> str:
    """At import, before build_mod. Plans only. Returns a one-line note (also logged)."""
    try:
        if _dev():
            _state["startup"] = "development install (no assets manifest): files from tools/install.py"
        else:
            ok, todo = assets.plan()
            state, kind = assets.removal_kind()
            _state["ready_at_start"] = state is None and not [e for e in todo if e.get("needed")]
            if state is not None:
                _state["startup"] = f"removed ({kind}, {state})"
            elif not todo:
                _state["startup"] = f"all {len(ok)} game files present"
            else:
                _state["startup"] = f"{len(todo)} of {len(ok) + len(todo)} game files to build"
    except Exception:  # noqa: BLE001
        _state["startup"] = "setup failed: " + traceback.format_exc().splitlines()[-1]
    _log(_state["startup"])
    return _state["startup"]


# --- install -----------------------------------------------------------------------------------------------------------
def on_enable(importing: bool) -> None:
    """The mod turned on: at import (enabled last time, or a first launch) or in MODS. Before his registration."""
    if not importing:
        # turned on in MODS: the main menu has started this launch already, but with the mod off its menu-start hook
        # was off too, so the build waited for a start it had missed (user, 2026-10-12: no progress after turning
        # the mod on). The startup is long over: slices and DLC installs are safe now.
        from . import package
        package._state["frontend"] = True
    if _dev():
        return
    try:
        from . import character
        state, kind = assets.removal_kind()
        if kind == "manual":
            _log("removed with `enforcer setup remove`: `enforcer setup build` puts him back")
            return
        if kind == "disabled":
            assets.clear_removal()
            _state["purge"] = None
            _cancel_purge_timer()
            _log("mod on again: his files are rebuilt")
            if importing:          # nothing of his is open yet: the files there now count as there at startup
                _state["ready_at_start"] = not _needed_todo()
        if not importing:
            # turned on in MODS: whatever this launch planned at startup (with the mod off) is void; the files are
            # (re)built now and he is activated like on a first launch (2026-10-12: "activation: not needed" from the
            # mod-off startup's plan kept him from ever being activated; the bar sat at 97%)
            _state.update(ready_at_start=False, activated=False, activation=None, needed=None, needed_handled=False,
                          built=None, shown=False, told_menu=False, bar_first=None, bar_shown=0.0, pass_asked=None,
                          pass_started=False, stuck_logged=False, told_adding=False)
        character.reset_file_check()
        from . import audio
        audio._state["want_entry"] = True
        if importing:
            _build_audio_first()
            # built during the import, before anything opened them: they count as there at startup
            _state["ready_at_start"] = not _needed_todo()
        _start_build("import" if importing else "mod enabled")
    except Exception:  # noqa: BLE001
        _log("enable: " + traceback.format_exc().splitlines()[-1])


def _build_audio_first() -> None:
    """At import: his audio packs, contver.bin and WillowDlc.ini right now (no LZO, under a second; this is the SDK's
    import thread, not the game's), so the DLC compat pass that follows the imports can install his folder (audio.py
    appends its entry). The packages follow in the paced background build."""
    small = {e["path"] for e in assets.plan()[1] if e["path"].startswith("DLC/Wilhelm/Compat/Audio/")
             or e["path"].endswith(("/contver.bin", "/WillowDlc.ini"))}
    tps = assets.find_tps()
    if tps is None:
        return
    if small:
        t0 = time.perf_counter()
        res = assets.build(paths=small)
        _log(f"audio packs and DLC stamps built at import for the compat pass: {len(res.get('built', []))} of "
             f"{len(small)} in {time.perf_counter() - t0:.1f}s" + (f"; failed {res.get('failed')}" if res.get("failed") else ""))
    # his voice and skill text in the game's other languages (languages.py): before the compat pass too, so the DLC
    # bundle lists them; a no-op (a stat per file) once they are there
    try:
        t0 = time.perf_counter()
        note = assets.ensure_languages(tps_root=tps)
        if note:
            _log(f"other languages: {note} ({time.perf_counter() - t0:.1f}s)")
    except Exception:  # noqa: BLE001  English stays whatever happens here
        _log("other languages: " + traceback.format_exc().splitlines()[-1])


def _start_build(why: str) -> bool:
    if assets.busy():
        return False
    ok, todo = assets.plan()
    if not todo:
        return False
    tps = assets.find_tps()
    if tps is None:
        _log("Borderlands: The Pre-Sequel was not found, so Wilhelm's files cannot be built. Install it, or tell the mod "
             "where it is: enforcer setup path <folder>")
        return False
    # heads / skins made from a Pre-Sequel DLC this PC does not have can never be built here: they stay out (customs
    # hides them) and do not start a build on every launch; his roster files need only the base game (0.9.2)
    can = [e for e in todo if e.get("needed") or not assets.missing_sources(e, tps)]
    if not can:
        _log(f"{len(todo)} head / skin file(s) need Pre-Sequel DLC files this PC does not have: left out "
             f"(enforcer setup status)")
        return False
    _state.update(built=None, shown=False, needed=None, needed_handled=False, told_menu=False, bar_first=None,
                  bar_shown=0.0,
                  build_t0=time.perf_counter())
    # all_needed: his heads and skins too before "ready" (previewing one not built yet crashed the game, 2026-10-12)
    assets.start_background(on_done=_built, on_needed=_needed_built, paced=True, all_needed=True,
                            paths={e["path"] for e in can})
    _pump(True)
    n = len([e for e in can if e.get("needed")])
    _log(f"building {len(can)} of {len(ok) + len(todo)} game files in the background ({why}; {n} of them for the roster)"
         + (f"; {len(todo) - len(can)} head / skin file(s) left out (they need Pre-Sequel DLC files this PC does not "
            f"have)" if len(can) < len(todo) else ""))
    return True


def _pump(on: bool) -> None:
    if on != _state["pumping"]:
        from . import package
        package.build_pump(on)
        _state["pumping"] = on


def frame() -> None:
    """Game thread, every rendered frame while a build runs (package._build_pump): its slice, then poll()."""
    from . import package
    if pace.active() and package.frontend_seen():
        # never before the main menu: the SDK imports mods on its own thread and the DLC compat pass runs then
        # (pace.py, the 2026-10-12 startup hang); the worker waits parked until the menu is up
        now = time.perf_counter()
        if now - _state["menu_at"] > 1.0:
            _state["menu_at"] = now
            _state["menu"] = at_main_menu()
            # another Python thread busy (another mod's worker, the SDK's import thread): no slice while it runs, or a
            # slice could hand it the GIL inside our frame; threads that stay for 20 s are taken as idle (logged once)
            others = pace.other_python_threads()
            if not others:
                _state["others_since"] = None
            elif _state.get("others_since") is None:
                _state["others_since"] = now
            _state["others"] = others
        others_for = now - _state["others_since"] if _state.get("others_since") is not None else 0.0
        if _state.get("others") and others_for < 20.0:
            pass
        else:
            if _state.get("others") and not _state.get("others_logged"):
                _state["others_logged"] = True
                _log(f"build: other Python threads present for 20 s, taken as idle: {_state['others']}")
            assets.pump(MENU_BUDGET if _state["menu"] else GAME_BUDGET)
        if now - _state.get("beat", 0.0) > 10.0:
            _state["beat"] = now
            _log(f"build: {assets.status_text()}; {pace.report()}")
        if now - _state.get("toast_at", 0.0) > 1.5 and not _state["activated"] and _state["activation"] != "failed":
            _state["toast_at"] = now
            pr = assets.progress()
            if pr["needed_total"] and pr["needed_bytes"] < pr["needed_total"]:
                frac = max(pr["roster"], _state.get("bar_shown", 0.0))      # never backwards
                _state["bar_shown"] = frac
                _toast(progress_line(frac, now), step_text(pr))
            elif pr["needed_total"] and not _state["menu"]:
                _toast("He joins the character select at the main menu", "Wilhelm is built")
        elif now - _state.get("toast_at", 0.0) > 1.5 and _state["activated"]:
            # after he is ready the heads and skins finish quietly (user, 2026-10-12: no message after "ready"; the
            # log's heartbeat still counts them)
            _state["toast_at"] = now
            _toast(None)
    elif not pace.active():
        pace.pump(0.0)                                      # a finished build: the GC back on (if a slice left it off)
        if _state["activated"]:
            _toast(None)                                    # the heads and skins are done
    _state["in_frame"] = True
    try:
        poll()
    finally:
        _state["in_frame"] = False


def his_save_waits() -> bool:
    """His files are being built (or wait for their activation) this launch: a save of his the menu tries to load now
    is loaded again once he is activated (character._fix_load_result)."""
    return not _dev() and not _state["activated"] and (assets.busy() or _state["activation"] == "pending")


def _needed_built(result: dict) -> None:
    """From the build thread: the roster's files are done (the cosmetics keep building)."""
    _state["needed_seen_at"] = time.perf_counter()
    _state["needed"] = result


def _built(result: dict) -> None:
    """From the build thread: kept for poll() on the game thread; a removal asked for while it ran happens now."""
    _state["built"] = result
    _state["shown"] = False
    if _state["remove_when_stopped"]:
        _state["remove_when_stopped"] = False
        try:
            assets._say(None, "removal after the stopped build: " + assets.remove("disabled")["text"])
        except Exception:  # noqa: BLE001
            assets._say(None, "removal after the stopped build failed: " + traceback.format_exc().splitlines()[-1])


def files_ready_this_launch() -> bool | None:
    """His roster files are usable now: present and current, and either there at startup or activated after a build
    this launch (activate: the order a normal launch has). None: a dev install, the caller checks the files itself."""
    ready = assets.needed_ready()
    if ready is None:
        return None
    if not ready:
        return False
    if _state["ready_at_start"] or _state["activated"]:
        return True
    res = _state["built"] or _state["needed"] or assets.last_result()
    needed = {e["path"] for e in assets.manifest()["targets"] if e.get("needed")}
    return not any(p in needed for p in res.get("built", []) + res.get("created", []))


def at_main_menu() -> bool:
    try:
        from mods_base import ENGINE
        return "menumap" in str(ENGINE.GetCurrentWorldInfo().GetMapName(True)).lower()
    except Exception:  # noqa: BLE001
        return False


def poll() -> None:
    """Game thread (PlayerTick, the main menu's start): the build's log lines, the activation once the roster's files
    are built, then once what the whole build means for the player."""
    for line in assets.take_lines():
        _log(line)
    if _state["pumping"] and not assets.busy() and not _state.get("in_frame") and _state["activation"] != "pending":
        _pump(False)           # never from inside its own PostRender call (PlayerTick / roster read / menu start)
        if _state["activated"]:
            _toast(None)       # the heads and skins are done: the corner message goes
    nd = _state["needed"]
    if nd is not None and not _state["needed_handled"]:
        _state["needed_handled"] = True
        failed = assets.needed_failures(nd)
        if failed:
            _report_failures(nd, failed)
        elif not nd.get("stopped") and not files_ready_this_launch():
            _state["activation"] = "pending"
            _pump(True)            # its frame hook polls until the activation is done
    if _state["activation"] == "pending":
        _try_activate()
    _check_stuck()
    res = _state["built"]
    if res is None or _state["shown"]:
        return
    _state["shown"] = True
    on_built(res)


def _check_stuck() -> None:
    """The roster files are built, he is not activated, and nothing is on the way: say so instead of a bar that waits
    forever (the 2026-10-12 97% case)."""
    nd = _state["needed"]
    if nd is None or _state["activated"] or _state["activation"] in ("pending", "running", "failed") or \
            _state.get("stuck_logged"):
        return
    if assets.needed_failures(nd) or nd.get("stopped"):
        return
    t = _state.setdefault("needed_seen_at", time.perf_counter())
    if time.perf_counter() - t < 5.0:
        return
    _state["stuck_logged"] = True
    from . import character
    _toast(None)
    if character.registered():
        _log(f"build done; he was registered without an activation (activation {_state['activation']}, ready at "
             f"startup {_state['ready_at_start']}): his files count as installed")
        return
    _log(f"build done but no activation started (activation {_state['activation']}, ready at startup "
         f"{_state['ready_at_start']}, files ready {files_ready_this_launch()}): asking for it now")
    _state["activation"] = "pending"
    _pump(True)


def _try_activate() -> None:
    from . import package
    if not package.frontend_seen():
        return                                   # the main menu's start polls again
    if not at_main_menu():
        if not _state["told_menu"]:
            _state["told_menu"] = True
            _log(MENU_TEXT)
            _dialog(MENU_TEXT)
        return
    # no DLC rescan of any kind mid-session (2026-10-13: a full RefreshDLC, and a scoped one with InstallAllDLC
    # blocked, both took Mercenary Day's NPC dialogue): activate() opens his packs with audio.install_direct; if they
    # stay shut, his sounds start after a restart
    if not _state.get("told_adding"):
        _state["told_adding"] = True                 # shown for a frame first: the activation itself takes one call
        _toast(progress_line(0.99, time.perf_counter()).split("  ")[0], "Adding Wilhelm to the character select")
        return
    _state["activation"] = "running"
    ok, note = activate("files built this launch")
    _state["activation"] = "done" if ok else "failed"
    if ok:
        _log(f"activated without a restart: {note} ({time.perf_counter() - _state['build_t0']:.0f}s after the build "
             f"started; build pacing: {pace.report()})")
        from . import character, saves
        # his saves parked while the mod was off come back now; a default save of his the menu could not load this
        # launch (his files were being built) is the default again and loads as the current character (saves.py)
        back = saves.after_activation()
        resumed = back == "loaded" or character.resume_his_save()
        _toast(None)
        text = READY_TEXT if not resumed else READY_TEXT + " Your last character, Wilhelm, is loaded again."
        if back == "available":
            text += " Your Wilhelm save is in Select Character."
        if _state.get("audio_open") is False:
            text += " (His sounds start after the next restart.)"
        _dialog(text)
    else:
        _toast(None)
        _log(f"activation failed ({note}): {RESTART_TEXT}")
        from . import saves
        saves.activation_failed(note)
        _dialog(RESTART_TEXT)


def activate(why: str) -> tuple:
    """Files built this launch -> Wilhelm playable now (see the module notes). (ok, note)."""
    from . import audio, character, customs, package
    _state["activated"] = True
    try:
        character.reset_file_check()
        package.reset_after_build()
        customs.reset_after_build()
        audio.reset_after_build()
        # his package must not load before his packs are open (its banks are made from what is open then): the
        # registration's own install-and-load is held back, then the compat pass's batch install for our folder with
        # him registered (audio.install_batch), then the package
        package._state["deferred"] = False
        audio._state["hold"] = True           # and no InstallNamedDLC before the batch install (the dev order)
        try:
            character.safe_register(why)      # roster + PackageDef 28
        finally:
            audio._state["hold"] = False
        problems = []
        if not character.registered():
            problems.append("not registered")
        else:
            if audio.on_disk() and audio.mounted() is not True:
                audio.install_direct(why)     # then package.activate: InstallNamedDLC + the package, as at a menu
            _state["audio_open"] = audio.mounted() if audio.on_disk() else None
            if _state["audio_open"] is False:
                _log("his audio pack is mapped but not open in the engine: his sounds start after a restart")
            if not package.loaded():
                package.activate(why)
            if not package.loaded():
                problems.append("GD_Wilhelm_SF not loaded")
            if audio.on_disk() and not audio.installed():
                problems.append("audio not installed")
        if problems:
            raise RuntimeError(", ".join(problems))
        return True, f"registered, audio {audio.mapped()}, package resident"
    except Exception as e:  # noqa: BLE001
        _state["activated"] = False
        try:
            character.reset_file_check()
            character.unregister("activation failed")
        except Exception:  # noqa: BLE001
            pass
        return False, str(e) if isinstance(e, RuntimeError) else traceback.format_exc().splitlines()[-1]


def _report_failures(res: dict, failed: list) -> None:
    why = dict(res.get("failed", []) + res.get("skipped", []))
    if res.get("hint"):
        # another version of the Pre-Sequel (assets.tps_store): which one, and the one step that helps
        msg = f"Wilhelm could not be built from your Pre-Sequel files. {res['hint']}"
    else:
        msg = (f"{len(failed)} of Wilhelm's files could not be built from your Pre-Sequel files "
               f"({failed[0].rsplit('/', 1)[-1]}: {why.get(failed[0], '?')}). Console: enforcer setup status.")
    _log(msg)
    try:
        from . import saves
        saves.activation_failed("build failed")      # a default moved off his save stays on the other one
    except Exception:  # noqa: BLE001
        pass
    _dialog(msg)


def on_built(res: dict) -> None:
    """The whole build is done (cosmetics included). His heads and skins are looked at again: what was built is listed,
    what could not be (a source the player's Pre-Sequel lacks, a failed build) stays out, with the reason logged."""
    try:
        from . import customs
        customs.availability_changed("build done")
    except Exception:  # noqa: BLE001
        _log("cosmetics after the build: " + traceback.format_exc().splitlines()[-1])
    if res.get("stopped"):
        return
    failed = assets.needed_failures(res)
    if failed and not _state["needed_handled"]:
        _report_failures(res, failed)
    elif res.get("failed") or res.get("skipped"):
        n = len(res.get("failed", [])) + len(res.get("skipped", []))
        _log(f"{n} cosmetic file(s) could not be built (those heads / skins are left out, he is playable): "
             f"enforcer setup status")
    else:
        _log(f"build complete: {len(res.get('built', []))} file(s) in {res.get('seconds', 0):.0f}s; pacing: {pace.report()}")


BAR_CELLS = 20


def progress_line(frac: float, now: float) -> str:
    """ "[#########-----------] 45%  about 20 s left": ASCII only (BL2's UI font), short enough for the corner box.
    The estimate comes from the pace since the bar first moved, once it has moved 5% (the worker waits for the menu)."""
    frac = max(0.0, min(0.99, frac))
    cells = int(frac * BAR_CELLS)
    line = f"[{'#' * cells}{'-' * (BAR_CELLS - cells)}] {int(frac * 100)}%"
    first = _state.get("bar_first")
    if first is None or frac < first[1]:
        if frac > 0.0:
            _state["bar_first"] = (now, frac)
    elif frac - first[1] >= 0.05:
        left = (now - first[0]) / (frac - first[1]) * (1.0 - frac)
        line += f"  about {max(5, int(left / 5 + 1) * 5)} s left"
    return line


STEPS = (("/Audio/", "Building his sounds"), ("/GD_Wilhelm_SF.upk", "Building his character ({mb} MB)"),
         ("/GD_Wilhelm_UI.upk", "Building his menu art"), ("/GD_Wilhelm_Customs.upk", "Building his outfit list"),
         ("/contver.bin", "Writing his DLC files"), ("/WillowDlc.ini", "Writing his DLC files"),
         ("/CD_Wilhelm_", "Building his heads and skins"))


def step_text(pr: dict) -> str:
    """What the build is doing now, in plain words (the corner message's first line)."""
    cur = pr.get("current") or ""
    if not cur:
        return "Finishing" if pr.get("phase") == "done" else "Checking your Pre-Sequel files"
    for key, text in STEPS:
        if key in cur:
            try:
                size = next(e["size"] for e in assets.manifest()["targets"] if e["path"] == cur)
            except Exception:  # noqa: BLE001
                size = 0
            return text.format(mb=int(round(size / 1e6)))
    return "Building Wilhelm"


def _toast(subtitle, step: str | None = None) -> None:
    """BL2's own non-blocking corner message (OnlineMessageGFxMovie: the "Loading default character" kind): "Installing
    the Enforcer: <step>" over the bar line; None hides it. Cheap: every 1.5 s at most. ASCII only (BL2's UI font)."""
    try:
        from mods_base import get_pc
        movie = get_pc().GetOnlineMessageMovie()
        if movie is None:
            return
        if subtitle is None:
            if _state.get("toast_shown"):
                _state["toast_shown"] = False
                movie.Hide()
            return
        movie.DisplayMessageAndSubtitle(Message=f"Installing the Enforcer: {step or 'building Wilhelm'}",
                                        Subtitle=subtitle)
        _state["toast_shown"] = True
    except Exception:  # noqa: BLE001
        if not _state.get("toast_failed"):
            _state["toast_failed"] = True
            _log("progress message: " + traceback.format_exc().splitlines()[-1])


def _dialog(message: str) -> None:
    try:
        from mods_base import get_pc
        get_pc().GFxUIManager.ShowTrainingDialog(Message=message, Title="Enforcer", PauseDuration=0.0, StatusMenuTab=0,
                                                 bNoPause=True)
    except Exception:  # noqa: BLE001  no menu yet: the log has it
        pass


# --- uninstall ---------------------------------------------------------------------------------------------------------
def _automated_disable() -> bool:
    """mods_base's deregister_mod (a reload of the mod) disables without the player asking: no uninstall then."""
    f = sys._getframe(1)
    while f is not None:
        if f.f_code.co_name == "deregister_mod":
            return True
        f = f.f_back
    return False


def on_disable() -> str:
    """The mod turned off in MODS (after its roster tiles went). Release installs only."""
    if _dev():
        return "development install: files kept"
    if _automated_disable():
        return "automated disable (mod reload): files kept"
    _state.update(activation=None, activated=False, ready_at_start=False, needed=None, needed_handled=True)
    _toast(None)
    try:
        from . import audio
        audio._state["want_entry"] = False
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import character
        character.reset_file_check()
    except Exception:  # noqa: BLE001
        pass
    stopped = assets.stop_background(wait=8.0)
    _pump(False)
    if not stopped:
        _state["remove_when_stopped"] = True
        note = "the build is stopping; his files are removed when it has"
        if assets.busy() or not _state["remove_when_stopped"]:
            pass
        else:                                      # it stopped between the wait and the flag: _built did not see it
            _state["remove_when_stopped"] = False
            note = assets.remove("disabled")["text"]
    else:
        note = assets.remove("disabled")["text"]
    _log(f"mod off: {note}")
    _dialog(REMOVED_TEXT)
    return note


def after_import(enabled: bool) -> None:
    """At import, after build_mod and the first-launch enable: a launch with the mod off deletes what is left of his
    files (nothing of ours is open yet); a pending manual removal is finished."""
    if _dev():
        return
    try:
        state, kind = assets.removal_kind()
        if enabled:
            if state == "pending" and kind == "manual":
                _purge("manual removal")
            return
        _state["ready_at_start"] = False                 # off at launch: nothing of his counts as installed
        if assets.ours_on_disk() or state == "pending":
            _purge("mod off at launch")
    except Exception:  # noqa: BLE001
        _log("removal at import: " + traceback.format_exc().splitlines()[-1])


def _purge(why: str) -> None:
    from . import audio
    if audio.listed_by_scan():
        # the startup scan listed our folder (its contver.bin was there): the compat pass will install that entry;
        # the files go right after it (audio.py's always-on POST hook), or after PURGE_FALLBACK_S at the latest
        _state["purge"] = why
        _log(f"removal ({why}) waits for the DLC compat pass: the startup scan listed our folder")
        t = threading.Timer(PURGE_FALLBACK_S, lambda: _purge_now(why, timer=True))
        t.daemon = True
        t.name = "enforcer-purge-timer"              # pace.other_python_threads ignores our own idle threads
        t.start()
        _state["purge_timer"] = t
        return
    _purge_now(why)


def _purge_now(why: str, timer: bool = False) -> None:
    if timer and _state["purge"] is None:
        return                                    # the compat pass did it, or the mod is on again
    _state["purge"] = None
    _cancel_purge_timer()
    state, kind = assets.removal_kind()
    if state == "pending" and kind == "manual":
        note = assets.finish_removal()
    else:
        note = assets.remove(kind or "disabled")["text"]
    msg = f"removal ({why}{', fallback timer' if timer else ''}): {note}"
    if timer:
        assets._say(None, msg)                     # not the game thread
    else:
        _log(msg)


def _cancel_purge_timer() -> None:
    t = _state.pop("purge_timer", None)
    if t is not None and t is not threading.current_thread():
        t.cancel()


def after_compat_pass() -> None:
    """audio.py's always-on POST hook on InstallAllDLC."""
    why = _state["purge"]
    if why is not None:
        _purge_now(why + ", after the compat pass")


def rebuild_damaged(why: str) -> bool:
    """customs.ensure_data found one of his head / skin files damaged (not the manifest's size or hash): it is never
    loaded, and a background build makes it again (any time; the cosmetics build quietly once he is activated)."""
    if _dev() or assets.busy() or assets.removed():
        return False
    started = _start_build(why)
    _log(f"{why}: " + ("rebuilding it in the background" if started else "could not start a rebuild "
                                                                        "(enforcer setup status)"))
    return started


# --- console -----------------------------------------------------------------------------------------------------------
def status() -> str:
    act = _state["activation"] or ("not needed" if _state["ready_at_start"] else "none")
    return f"{assets.status_text()} (at startup: {_state['startup']}; activation: {act})"


def cosmetics_status() -> str:
    """The `enforcer setup status` line on his heads and skins: which are left out, and why."""
    try:
        from . import customs
        av = customs.availability()
        bad = {k: v for k, v in av.items() if v[0] != "ok"}
        if not bad:
            return f"heads and skins: all {len(av)} available"
        return f"heads and skins: {len(bad)} of {len(av)} unavailable: {customs.unavailable_text(bad)}"
    except Exception:  # noqa: BLE001
        return "heads and skins: check failed: " + traceback.format_exc().splitlines()[-1]


def command(words: list) -> None:
    what = words[0].lower() if words else "status"
    if what == "status":
        _log(status())
        _log(cosmetics_status())
    elif what == "where":
        _log(f"game {assets.GAME_ROOT}; TPS {assets.find_tps()}; Steam libraries {assets._steam_libraries()}; "
             f"Epic {assets._epic_installs()[:5]}; GOG {assets._gog_installs()[:5]}")
    elif what == "path" and len(words) > 1:
        _log(assets.set_tps_path(" ".join(words[1:])))
    elif what == "build":
        assets.clear_removal()
        if _dev():
            _log("development install (no assets manifest): python tools/install.py")
            return
        from . import character
        character.reset_file_check()
        if assets.busy():
            _log("a build is already running")
        elif _start_build("enforcer setup build"):
            _log("building in the background; enforcer setup status shows how far it is")
        else:
            _log("nothing to build (or the Pre-Sequel was not found: enforcer setup where)")
    elif what == "check":
        # every source file against the release's manifest (for a player whose build fails: another version of the
        # Pre-Sequel, the native Linux one, a damaged install); a few seconds, on this thread
        try:
            assets.check_sources(deep=3)
        except Exception:  # noqa: BLE001
            _log("check failed: " + traceback.format_exc().splitlines()[-1])
        for line in assets.take_lines():
            _log(line)
    elif what == "fingerprint":
        # names and hashes of every Pre-Sequel package the release builds from (no content): a player on another
        # version of the Pre-Sequel sends the file, the developer compares it (fingerprint.py)
        tps = assets.find_tps()
        if tps is None:
            _log("the Pre-Sequel was not found: enforcer setup path <Pre-Sequel folder>")
            return
        try:
            from . import fingerprint, languages
            out = os.path.join(assets.GAME_ROOT, "sdk_mods", "enforcer_fingerprint.txt.gz")
            _log(fingerprint.run(tps, out, assets.manifest(), languages.ci_path)
                 + " - please send this file with your enforcer_diag.log")
        except Exception:  # noqa: BLE001
            _log("fingerprint failed: " + traceback.format_exc().splitlines()[-1])
    elif what == "remove":
        _state.update(activation=None, activated=False, ready_at_start=False)
        assets.stop_background(wait=8.0)
        _pump(False)
        _log(assets.remove("manual")["text"])
    else:
        _log("enforcer setup status | path <Pre-Sequel folder> | build | check | fingerprint | remove | where")
