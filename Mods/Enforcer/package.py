"""
GD_Wilhelm_SF (tools/wilhelm_package.py): his pawn, body class, meshes, materials, animations and default head and
skin, loaded by full path from DLC/Wilhelm/Compat/Content (the Zane mod's rule: nothing of the mod in BL2's own
folders) and kept resident for the session.

When: the first rendered frame (menus included: the in-game menus pause PlayerTick, PostRender keeps running), a
Wilhelm save loading (WillowPlayerController.FinishSaveGameLoad, the Jack mod's one safe place to load before a
session), and as a last resort right before the native pawn loader is asked for his archetype. Never at import:
packages loaded during mod init race the engine's startup linking (the Jack mod's "mislinked" crashes).

After loading: his objects get RF_RootSet (never collected, never reloaded with cooked values), and his package names
go into WillowPlayerPawnDataManager.LoadedOnDemandPackageNames, which lets the native LoadPlayerPawnDataAsync take
his class's PawnArchetypePath (GD_Enforcer_Streaming.Pawn_Enforcer) without looking for GD_Enforcer_Streaming_SF on
disk by name (the Jack mod's characterslot: "without the native async pawn loader hanging forever"). The manager is
re-created per map, so the names are re-checked on every level start.

Files built this launch (setup.py's restartless first launch): nothing here loads while his files are not ready
(character.files_ready: absent, being built, or built but not yet activated); setup.activate() then installs his audio
and loads the package in the same order as a normal launch's main menu (activate below).
"""
import os
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

PACKAGE = "GD_Wilhelm_SF"
CONTENT = os.path.join(character.GAME_ROOT, "DLC", "Wilhelm", "Compat", "Content")
SENTINEL = ("WillowPlayerPawn", character.PAWN_ARCHETYPE)
ROOTS = (SENTINEL,
         ("BodyClassDefinition", "GD_Enforcer_Streaming.BodyClass_Enforcer"),
         ("WillowOnDemandPackageMarker", "GD_Enforcer_Streaming.Marker.EnforcerMarker"),
         ("CustomizationData_Head", "CD_Wilhelm_Head_Default.Default"),
         ("CustomizationData_Skin", "CD_Wilhelm_Skin_Default.Default"),
         ("CustomizationDefinition", "GD_DefaultCustoms_Wilhelm.Wilhelm.Head_Default"),
         ("CustomizationDefinition", "GD_DefaultCustoms_Wilhelm.Wilhelm.Skin_Default"),
         ("SkeletalMesh", "CD_Heads_Enforcer_MainGame.Skel_Enf000"),
         ("MaterialInstanceConstant", "Char_Co_Enforcer.Material.Mati_Enforcer_Body"),
         ("MaterialInstanceConstant", "Char_Co_Enforcer.Material.Mati_Enforcer_Head"))
# the package of his archetype path first (the pawn loader's lookup), then the ones his default customizations name
ON_DEMAND_NAMES = ("GD_Enforcer_Streaming", PACKAGE, "GD_DefaultCustoms_Wilhelm", "CD_Wilhelm_Head_Default",
                   "CD_Wilhelm_Skin_Default")
RF_ROOTSET = 0x4000
_state = {"load_failed": False, "logged": set()}


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{character.TAG} {msg}")


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


UI_PACKAGE = "GD_Wilhelm_UI"
UI_SENTINEL = "UI_Wilhelm.AAIcon-WilhelmAA"


def loaded() -> bool:
    return _find(*SENTINEL) is not None


def ensure_loaded(why: str, may_load: bool = True) -> bool:
    """GD_Wilhelm_SF resident, his objects rooted and his package names registered."""
    if not loaded():
        if not may_load or _state["load_failed"]:
            return False
        path = os.path.join(CONTENT, PACKAGE + ".upk")
        if not os.path.exists(path):
            _state["load_failed"] = True
            _log(f"{path} missing: Wilhelm is not installed (python tools/install.py)")
            return False
        t0 = time.perf_counter()
        # GD_Wilhelm_UI first: his skills import their icon movies from it (UI_Wilhelm.*), and an import whose object
        # is not resident when GD_Wilhelm_SF loads stays None (black skill icons, 2026-10-04)
        ui = os.path.join(CONTENT, UI_PACKAGE + ".upk")
        if os.path.exists(ui) and _find("SwfMovie", UI_SENTINEL) is None:
            try:
                unrealsdk.load_package(ui)
            except Exception as e:  # noqa: BLE001
                _log(f"loading {UI_PACKAGE} failed: {e} (skill icons will be blank)")
        try:
            unrealsdk.load_package(path)
        except Exception as e:  # noqa: BLE001
            _state["load_failed"] = True
            _log(f"loading {PACKAGE} failed: {e}")
            return False
        if not loaded():
            _state["load_failed"] = True
            _log(f"{PACKAGE} loaded but {SENTINEL[1]} is not in it: an old build?")
            return False
        _log(f"{PACKAGE} loaded in {1000 * (time.perf_counter() - t0):.0f} ms ({why})")
    rooted = 0
    for cls, path in ROOTS:
        obj = _find(cls, path)
        if obj is None:
            if (cls, path) not in _state["logged"]:
                _state["logged"].add((cls, path))
                _log(f"{path} not in {PACKAGE}")
            continue
        try:
            if not int(obj.ObjectFlags) & RF_ROOTSET:
                obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
                rooted += 1
        except Exception:  # noqa: BLE001
            pass
    if rooted:
        _log(f"{rooted} of his objects rooted")
    if not _state.get("referencer_built"):
        # every object of his, not only these: nothing else roots the package (rooting.py)
        from . import rooting
        _state["referencer_built"] = True
        rooting.refresh(why)
    register_names(why)
    return True


def register_names(why: str = "") -> None:
    """His package names in every live pawn data manager's LoadedOnDemandPackageNames (it is rebuilt per map)."""
    added = []
    for mgr in unrealsdk.find_all("WillowPlayerPawnDataManager"):
        try:
            if mgr is None or mgr.Name.startswith("Default__"):
                continue
            have = {str(n) for n in mgr.LoadedOnDemandPackageNames}
            for name in ON_DEMAND_NAMES:
                if name not in have:
                    mgr.LoadedOnDemandPackageNames.append(name)
                    added.append(name)
        except Exception as e:  # noqa: BLE001
            _log(f"LoadedOnDemandPackageNames: {e}")
    if added:
        _log(f"on-demand package names registered: {', '.join(dict.fromkeys(added))}" + (f" [{why}]" if why else ""))


@hook("WillowGame.WillowGameViewportClient:PostRender", Type.POST)
def _first_frame(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if _state.get("first_done"):
        return
    _state["first_done"] = True     # the hook itself is removed later, outside its own call (retire_first_frame)
    if not character.files_ready():
        # his files are being built this launch (setup.py): the package waits for their activation, which installs
        # his audio first (a package loaded before that makes empty banks), or for the next launch
        _state["deferred"] = True
        _log("first frame: his files are not ready; his package waits for setup's activation")
        return
    from . import audio
    if audio.wants_defer():
        # his banks are made as this package loads, from the packs mapped then: it waits for his DLC folder's
        # install at the main menu (audio.py), or his sounds would stay silent for the session
        _state["deferred"] = True
        _log("first frame: his package waits for his audio install at the main menu")
        return
    _load_and_register("first frame")


@hook("WillowGame.WillowGameViewportClient:PostRender", Type.POST, hook_identifier="enforcer_build_pump")
def _build_pump(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """While setup's paced build runs (never in HOOKS: setup turns it on and off): the build's slice of this frame."""
    try:
        from . import setup
        setup.frame()
    except Exception:  # noqa: BLE001
        _log("build pump: " + traceback.format_exc().splitlines()[-1])


def build_pump(on: bool) -> None:
    try:
        if on:
            _build_pump.enable()
        else:
            _build_pump.disable()
    except Exception:  # noqa: BLE001
        _log("build pump: " + traceback.format_exc().splitlines()[-1])


def retire_first_frame() -> None:
    """The PostRender hook ran every rendered frame for the whole session after its one job (2026-10-11 audit): removed
    once it has run, from the main menu's start or the player tick (never from inside its own call). A re-enable of the
    mod puts it back; it returns at once and is removed again."""
    if _state.get("first_done") and not _state.get("first_retired"):
        _state["first_retired"] = True
        try:
            _first_frame.disable()
        except Exception:  # noqa: BLE001
            pass


def first_frame_retired() -> bool:
    return bool(_state.get("first_retired"))


def _load_and_register(why: str) -> None:
    try:
        if ensure_loaded(why):
            from . import audio, customs
            customs.register(why)
            audio.bind(why)
            character.apply_art(why)
            character.apply_hud_art(why=why, force_scan=True)     # his package just loaded: look now
            character.apply_cooldown(why)
            from . import classmods
            classmods.after_package_load(why)     # his class mods' libraries before any save can load
    except Exception:  # noqa: BLE001
        _log(f"{why} load failed: " + traceback.format_exc().splitlines()[-1])


def _install_then_load(why: str) -> None:
    """His DLC folder installed (audio.py), then his package if the first frame left it waiting. Needs the main menu
    (an install during startup linking crashes) and his registration (the engine mounts DLC audio per registered
    package definition: before it, the install maps nothing of his, 2026-10-06 silent run)."""
    from . import audio
    if not _state.get("frontend") or not character.registered():
        return
    try:
        if audio.needs_registered_install():
            # registered after the DLC pass that installed our folder (late Tulip, 2026-10-13: the tester's silent
            # session): setup.activate's proven order, the batch install with him registered, before the package
            audio.install_batch(f"{why}, registered after the DLC pass")
        audio.install_now(why)
    except Exception:  # noqa: BLE001
        _log("audio install: " + traceback.format_exc().splitlines()[-1])
    if _state.pop("deferred", False):
        _load_and_register(f"{why}, after his audio install")


@hook("WillowGame.FrontendGFxMovie:Start", Type.PRE)
def _on_frontend(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _state["frontend"] = True
    retire_first_frame()
    if character.registered():
        character.apply_art("main menu")        # before the menu draws its player list / class icon
    _install_then_load("main menu")
    try:
        from . import setup
        setup.poll()                            # a build that finished before the menu: its activation waited for it
    except Exception:  # noqa: BLE001
        _log("main menu setup poll: " + traceback.format_exc().splitlines()[-1])


def frontend_seen() -> bool:
    """The main menu has started once this launch (DLC installs are safe from then on)."""
    return bool(_state.get("frontend"))


def reset_after_build() -> None:
    """His files were (re)built this launch: forget the failures recorded while they were missing."""
    _state["load_failed"] = False
    _state["logged"] = set()


def activate(why: str) -> bool:
    """setup.activate, after registration: his audio installed, then GD_Wilhelm_UI + GD_Wilhelm_SF loaded and
    everything that follows a load (customs, banks, art, class mods), as at a normal launch's main menu. True when his
    package is resident afterwards."""
    if not _state.get("frontend") or not character.registered():
        return False                            # never before the menu (install), never unregistered (no mapping)
    _state["deferred"] = True
    _install_then_load(why)
    return loaded()


def after_registration(why: str) -> None:
    """character.register: Wilhelm's package definition is on the DLC manager's list now."""
    _install_then_load(f"registration ({why})")


@hook("WillowGame.WillowPlayerPawnDataManager:LoadPlayerPawnDataAsync", Type.PRE)
def _before_pawn_data(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The native pawn loader asked for his archetype (a stand-in, his save, his spawn): his package must be resident
    and named by now; a load here is the fallback (logged), the first frame should have done it."""
    try:
        path = str(args.PawnDataPath)
    except Exception:  # noqa: BLE001
        return
    if not path.startswith("GD_Enforcer_Streaming."):
        return
    if not character.files_ready():
        return                                  # being built this launch: nothing of his may load yet
    try:
        was = loaded()
        if not was:
            from . import audio
            if audio.wants_defer():
                audio.install_now("pawn data request")
            _state.pop("deferred", None)
        ensure_loaded("pawn data request")
        if not was:
            _log(f"his package was not resident when the pawn loader asked for {path}: loaded it there")
    except Exception:  # noqa: BLE001
        _log("pawn data request: " + traceback.format_exc().splitlines()[-1])


@hook("Engine.WorldInfo:NotifyMatchStarted", Type.PRE)
def _on_level_start(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        if loaded():
            register_names("level start")
            from . import audio
            audio.bind("level start")
            try:
                map_name = str(obj.GetMapName(False))
            except Exception:  # noqa: BLE001
                map_name = "?"
            character.diag(f"audio: level start {map_name}: {audio.wwise_pools_line()}")
    except Exception:  # noqa: BLE001
        pass


HOOKS = [_first_frame, _on_frontend, _before_pawn_data, _on_level_start]
