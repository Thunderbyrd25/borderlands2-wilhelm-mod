"""
Wilhelm on BL2's character select, as a DLC character built on Gaige (the Jack mod's characterslot route; the Zane
mod's character.py, ported from Zer0 back to Gaige).

The roster chain (the Jack mod's reverse-engineering of WillowGame):
    WillowGlobals.PlayerNameIdentifiers[]  <- the roster GetUISortedValidPlayerNameIdentifiers reads
        PlayerNameIdentifierDefinition .CharacterClassId -> PlayerClassIdentifierDefinition (also in
            WillowGlobals.PlayerClassIdentifiers[]) .DlcCharacterDef -> DownloadableCharacterDefinition
    WillowDownloadableContentManager .ContentPackages[] / .AllContent[] / .Characters[]
        DownloadableCharacterDefinition.PackageDef -> DownloadablePackageDefinition (PackageId)

His objects are built at runtime in GD_Wilhelm_Package from Gaige's: CharClass_Wilhelm from
GD_Tulip_Mechromancer.Character.CharClass_Mechromancer (her skill tree and action skill for now), the name and class
ids from hers, the default save from GD_TulipPackageDef.Profiles.Profile_Mechromancer. His class's
PawnArchetypePath is his own pawn (GD_Enforcer_Streaming.Pawn_Enforcer in GD_Wilhelm_SF, package.py); gate 1 showed
both the spawn (WillowGameInfo.SpawnDefaultPawnFor) and WillowPlayerController.ApplyCharacterClassDefaults (which
copies that archetype's BodyClass onto the pawn) must see it, and the stand-ins load it through the native
LoadPlayerPawnDataAsync, which takes it once "GD_Enforcer_Streaming" is in LoadedOnDemandPackageNames (package.py).

Package id 28 (the character mod ID registry: Jack 26, Zane 27): a save records it and the game hangs loading a save
whose package id no PackageDef has, so it never changes. Registration runs at import, after every DLC install pass
(InstallAllDLC POST), right before the main menu's default save load (ConditionalLoadDefaultSaveGame) and before every
roster read, level start and character-select switch (WillowGlobals is rebuilt on level transitions).

Late Gaige (2026-10-13; a tester who OWNS the Mechromancer pack got "Unloadable Save Data" and a silent Wilhelm): her
objects (Tulip_Startup_SF) arrive with BL2's DLC install, which can finish after our import. The press-start script
(decompiled: WillowGFxMoviePressStart.PerformStartupStep) is ordered: step 1 DoDlcEnumeration -> RefreshDLC (or, when
a refresh is already running, DlcRefreshCompleteFromBusy) -> RefreshDLCComplete -> InstallAllDLC (owned bundles AND
our compat folder, one InstallDLCs call) -> DlcRefreshComplete -> ... step 4 DoStartupDeviceSelection ->
NotifyInitialDeviceSelectionComplete -> LoadLastSavedSaveGame -> ConditionalLoadDefaultSaveGame. So every pass of the
startup sequence has finished before the default-save load: the pass's POST is the earliest point with her objects,
the default-save hook the last safe one. When her objects are missing at import his package definition (id 28) is
registered on its own (register_package_def: it needs nothing of hers), so the pass that installs our folder mounts
his packs (the engine mounts DLC audio per registered package definition); package.py falls back to the batch install
when the pass ran without it anyway. Hooks answer the licensing checks for his own objects only (matched by name), hand
out his default save, pass his save's licence check and clear the two "unloaded DLC" gates on loading his save.
"""
import os
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk import construct_object
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

TAG = "[Enforcer]"
PACKAGE_DEF_ID = 28
PACKAGE = "GD_Wilhelm_Package"
PACKAGE_DEF = "PackageDef_Wilhelm"
CHARACTER_DEF = "CharacterDef_Wilhelm"
CLASS_ID = "PlayerClassId_Wilhelm"
NAME_ID = "PlayerNameId_Wilhelm"
CLASS_DEF = "CharClass_Wilhelm"
SAVE_GAME = "Profile_Wilhelm"
CHARACTER_NAME = "Wilhelm"
# The level 30 boost (user, 2026-10-08: "add a boosted level 30 character option for wilhelm the same way we have on
# nisha and jack"): Commander Lilith & the Fight for Sanctuary's boosted start, a second name id whose DefaultSaveGame is
# a level 30 profile, built from Gaige's (her class mod replaced by his: boost_class_mod). Without the DLC's objects
# there is no boost.
BOOST_NAME_ID = "PlayerNameId_Wilhelm30"
BOOST_SAVE_GAME = "Profile_Wilhelm30"
BOOST_CHARACTER_NAME = "Wilhelm30"
BOOST_TEMPLATE_NAME_ID = "GD_Level30Character.Mechromancer.Mechromancer30"
BOOST_TEMPLATE_PROFILE = "GD_Level30Character.Mechromancer.Profile_Mechromancer30"
BOOST_DLC_CHAR_DEF = "GD_Level30Character.AnemoneDLCCharacterDef"
BOOST_UI_SORT_ORDER = 114                 # shared order: our level 30 tiles at 112 + order (Wilhelm 8 -> 114)
NAMES = (CHARACTER_NAME, BOOST_CHARACTER_NAME)
PAWN_ARCHETYPE = "GD_Enforcer_Streaming.Pawn_Enforcer"
# his skill tree (TPS's, copied into GD_Wilhelm_SF by tools/wilhelm_gate.py; tools/wilhelm_skills.py): a path STRING the
# engine resolves when the skill screen opens (the Jack mod's characterslot.py); Gaige's was inherited until 2026-10-04
SKILL_TREE = "GD_Enforcer_Streaming.SkillTree.SkillTree_Enforcer"
GAIGE_CLASS = "GD_Tulip_Mechromancer.Character.CharClass_Mechromancer"
GAIGE_PROFILE = "GD_TulipPackageDef.Profiles.Profile_Mechromancer"
GAIGE_PACKAGES = {GAIGE_CLASS: "GD_Tulip_Mechromancer", GAIGE_PROFILE: "GD_TulipPackageDef"}
OURS = {PACKAGE_DEF, CHARACTER_DEF}
GAME_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# his roster art (tools/wilhelm_ui.py: Gaige's icon movies on TPS's own Wilhelm images); the action-skill HUD icon stays
# Gaige's while he plays Deathtrap
UI_FILE = os.path.join(GAME_ROOT, "DLC", "Wilhelm", "Compat", "Content", "GD_Wilhelm_UI.upk")
ART = {"CharacterIconSwfMovie": "UI_Wilhelm.WilhelmIcon", "CoopCharacterIconSwfMovie": "UI_Wilhelm.WilhelmCoopIcon",
       "StatusMenuGFxPortrait": "UI_Wilhelm.WilhelmPortrait"}
RF_ROOTSET = 0x4000
_state = {"registered": False, "logged": set()}


def diag(msg: str) -> None:
    """Into the SDK log and sdk_mods/enforcer_diag.log when the "Diagnostic logging" setting is on, or always for the
    kept kinds (setup summaries, anything that failed): diag.py. It used to write every line forever (a 2 MB file,
    2026-10-11)."""
    from . import diag as _diag
    _diag.info(msg)


def detail(msg: str) -> None:
    """Diagnostic logging only (per-cast and per-tick lines)."""
    from . import diag as _diag
    _diag.detail(msg)


def _log(msg: str) -> None:
    diag(msg)


def _log_once(key, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        _log(msg)


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000     # PendingKill | Unreachable | BeginDestroyed...
# The live singletons by path (2026-10-11 audit): _globals() ran find_all("WillowGlobals") on every call (customs'
# 5 s tick, every roster read, character-select switch and level start), and _dlc_manager() another. Found once,
# then looked up by path; scanned again only when the path misses or the object is dying. register() rescans once
# when the cached roster lacks him (WillowGlobals is rebuilt on level transitions: the old one can linger until GC).
_paths = {"globals": None, "dlc": None, "hud_movie": None, "hud_scan_at": 0.0}


def _live_cached(key: str, cls: str, ok, rescan: bool = False):
    path = _paths.get(key)
    if path and not rescan:
        obj = _find(cls, path)
        try:
            if obj is not None and not int(obj.ObjectFlags) & RF_DEAD and ok(obj):
                return obj
        except Exception:  # noqa: BLE001
            pass
    found = list(unrealsdk.find_all(cls))
    real = []
    for o in found:
        try:
            if not o.Name.startswith("Default__") and not int(o.ObjectFlags) & RF_DEAD and ok(o):
                real.append(o)
        except Exception:  # noqa: BLE001
            continue
    _paths[key] = real[0]._path_name() if real else None
    return real[0] if real else (found[0] if found else None)


def _globals(rescan: bool = False):
    """The live WillowGlobals: find_all also returns the class default, whose roster is a single bogus entry."""
    return _live_cached("globals", "WillowGlobals", lambda g: len(g.PlayerNameIdentifiers) >= 4, rescan)


def _dlc_manager(rescan: bool = False):
    return _live_cached("dlc", "WillowDownloadableContentManager", lambda m: len(m.Characters) >= 1, rescan)


def globals_path() -> str:
    """The cached WillowGlobals path ('' before the first lookup): a new one per level, so customs keys its once-per-map
    checks on it."""
    return _paths.get("globals") or ""


# His files on disk, checked once per launch (the Jack mod's characterslot.files_ready_this_launch) and again when setup
# activates files built during it (reset_file_check): without them he is never put on the roster (a tile that loads
# nothing). His default head and skin are in GD_Wilhelm_SF itself
# (package.ROOTS: CD_Wilhelm_Head_Default / _Skin_Default), so the two packages are the whole list.
CONTENT_DIR = os.path.join(GAME_ROOT, "DLC", "Wilhelm", "Compat", "Content")
REQUIRED_FILES = ("GD_Wilhelm_SF.upk", "GD_Wilhelm_UI.upk")
_files = {"ready": None}


def files_ready() -> bool:
    """A release install asks the builder's manifest (setup.files_ready_this_launch: every file the roster needs present,
    the hash it was built to, and not made after the game started); a dev install (no manifest) the two files."""
    if _files["ready"] is None:
        from . import setup
        try:
            ready = setup.files_ready_this_launch()
        except Exception:  # noqa: BLE001  a broken manifest must not take the mod down: off the roster, logged
            diag("Wilhelm stays off the roster this launch: the file check failed: " + traceback.format_exc().splitlines()[-1])
            ready = False
        if ready is None:
            missing = [f for f in REQUIRED_FILES if not os.path.isfile(os.path.join(CONTENT_DIR, f))]
            ready = not missing
            if missing:
                diag(f"Wilhelm stays off the roster this launch: {', '.join(missing)} missing in {CONTENT_DIR} "
                     f"(python tools/install.py)")
        elif not ready:
            diag(f"Wilhelm stays off the roster this launch: his files are not built yet or were built during it "
                 f"(enforcer setup status: {setup.status()})")
        _files["ready"] = ready
    return _files["ready"]


def reset_file_check() -> None:
    """setup.activate: files built this launch are ready now; the next files_ready() asks again, and the one-time
    "missing" notes may be logged again."""
    _files["ready"] = None
    for key in ("no-art", "art-load", "art"):
        _state["logged"].discard(key)


def _object(cls: str, leaf: str, template=None):
    """GD_Wilhelm_Package.<leaf>, constructed (from the template when given) if it is not there yet, and rooted: an
    object nothing references is collected at the next map change."""
    obj = _find(cls, f"{PACKAGE}.{leaf}")
    if obj is None:
        pkg = _find("Package", PACKAGE) or construct_object("Package", None, PACKAGE)
        obj = (construct_object(cls, pkg, leaf, template_obj=template) if template is not None
               else construct_object(cls, pkg, leaf))
    try:
        if not int(obj.ObjectFlags) & RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass
    return obj


def _gaige(cls: str, path: str):
    """One of Gaige's template objects; her DLC packages load by name (Tulip is a startup-installed DLC)."""
    obj = _find(cls, path)
    if obj is None:
        try:
            unrealsdk.load_package(GAIGE_PACKAGES[path])
        except Exception:  # noqa: BLE001
            pass
        obj = _find(cls, path)
    return obj


DEFAULT_SAVE_WHY = "default save"
DLC_PASS_WHY = "DLC install pass"
EARLY_WHYS = (DEFAULT_SAVE_WHY, DLC_PASS_WHY)      # on the press-start screen, before the main menu

# Repro switch for the late-Gaige launch on a machine where Tulip installs before our import: the file
# sdk_mods/enforcer_late_tulip.txt (read once per launch). Present: the import registration acts as if Gaige's objects
# were not resident. Words in it (any order): "nodef" also skips the early package definition (0.9.0's behaviour: the
# tester's silent session), "nopass" skips the registration after the DLC pass (the default-save hook must do it).
LATE_FLAG_FILE = os.path.join(GAME_ROOT, "sdk_mods", "enforcer_late_tulip.txt")
_late = {"flags": None}


def late_flags() -> frozenset | None:
    """The repro switch's words, or None when the file is absent (normal play)."""
    if _late["flags"] is None:
        try:
            with open(LATE_FLAG_FILE, encoding="utf-8", errors="replace") as fh:
                _late["flags"] = frozenset(fh.read().lower().replace(",", " ").split()) | {"on"}
        except OSError:
            _late["flags"] = frozenset()
    return _late["flags"] or None


def _too_early(why: str) -> bool:
    """No package loads or object constructions yet (his art, his cooldown pool): at import (the engine's startup
    linking, the Jack mod's "mislinked" crashes), and at the DLC-pass and default-save registrations when they run on
    the press-start screen, before the main menu (FrontendGFxMovie:Start) has begun; the menu's own pass does them."""
    if why == "import":
        return True
    if why not in EARLY_WHYS:
        return False
    try:
        from . import package
        return not package.frontend_seen()
    except Exception:  # noqa: BLE001
        return True


HUD_AA_MOVIE ="AA-Wilhelm"      # TPS's UI_HUD_AAIcons.AA-Wilhelm (WilhelmCopy_UI_HUD_AAIcons in GD_Wilhelm_SF)


BAR_TEMPLATE = "GD_PlayerNameId.Soldier"        # Startup: always resident


def _bar_like_axton(name_id, why: str) -> None:
    """His duration bar: every GFxActionSkill* field but the portrait from Axton's name id. TPS gives him
    StartString 'wilhelm_action', a frame BL2's HUD movie does not have; with Gaige's DLC fields (her external clip
    removed) his bar showed as Maya's and never drained (2026-10-07). Axton's 'soldier_action' is BL2's plain bar,
    filled from ActionSkillTime."""
    src = _find("PlayerNameIdentifierDefinition", BAR_TEMPLATE)
    if src is None or name_id.GFxActionSkillStartString == src.GFxActionSkillStartString:
        return
    copied = 0
    for prop in dir(src):
        if not prop.startswith("GFxActionSkill") or prop == "GFxActionSkillPortrait":
            continue
        try:
            setattr(name_id, prop, getattr(src, prop))
            copied += 1
        except Exception:  # noqa: BLE001
            continue
    _log(f"HUD duration bar: {copied} fields from {BAR_TEMPLATE} ('{name_id.GFxActionSkillStartString}') [{why}]")


METER = "UI_Wilhelm.WilhelmAAMeter"     # GD_Wilhelm_UI (tools/wilhelm_hud.py)


def _bar_setup(name_id, why: str) -> None:
    """His bar: TPS's own meter (his bar + Wolf's health / shield) as a DLC bar clip, set up as Gaige's DLC bar is
    (her GFxActionSkill* fields, the Jack mod's route) with his clip; hud.py drives it. Without the clip (an old
    GD_Wilhelm_UI), Axton's plain bar."""
    meter = _find("SwfMovie", METER)
    if meter is None:
        _bar_like_axton(name_id, why)
        return
    try:
        # rooted for the session: unrooted, the map load's collection took it and level start fell back to Axton's
        # bar (2026-10-07); its References keep its textures
        if not int(meter.ObjectFlags) & RF_ROOTSET:
            meter.ObjectFlags = int(meter.ObjectFlags) | RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass
    if name_id.GFxActionSkillStartExternalClip == meter:
        return                  # set already (Gaige's class is not resident in a level: it fell back to Axton's)
    gaige = _find("PlayerClassDefinition", GAIGE_CLASS)
    src = gaige.CharacterNameId if gaige is not None else None
    for prop in (dir(src) if src is not None else ()):
        if prop.startswith("GFxActionSkill") and prop != "GFxActionSkillPortrait":
            try:
                setattr(name_id, prop, getattr(src, prop))
            except Exception:  # noqa: BLE001
                continue
    name_id.GFxActionSkillStartExternalClip = meter
    name_id.GFxActionSkillStartPath = "activeAbility"
    name_id.GFxActionSkillStartString = "dlc"
    name_id.GFxActionSkillHasBar = True
    name_id.GFxActionSkillDeferTimeToSkill = False
    _log(f"HUD bar: his meter clip {METER} (Gaige's DLC bar fields) [{why}]")


def apply_hud_art(name_id=None, why: str = "", force_scan: bool = False) -> None:
    """His HUD action-skill art: TPS's own movie, as the Jack and Nisha mods set theirs; no start clip (Gaige's is her
    Deathtrap bar art; user, 2026-10-07: "action skill icon in game still deathtrap"). By name among the loaded movies
    (the package rename moves its outer). Re-applied at every registration and after his package loads."""
    if name_id is None:
        g = _globals()
        name_id = next((n for n in g.PlayerNameIdentifiers if n is not None and n.Name == NAME_ID), None) if g else None
    if name_id is None:
        return
    ids = [n for n in (name_id, boost_name_id()) if n is not None]     # his level 30 entry too
    for nid in ids:
        _bar_setup(nid, why)
    if all(_is_hud_movie(nid.GFxActionSkillPortrait) for nid in ids):
        return                  # set already: no lookup (this runs at every registration)
    hud = _hud_movie(force_scan)
    if hud is None:
        if why != "import":
            _log_once("hud-missing", f"{HUD_AA_MOVIE} not resident ({why}): Gaige's HUD action-skill art stays")
        return
    for nid in ids:
        if nid.GFxActionSkillPortrait != hud:
            # the start clip is _bar_setup's (his meter); clearing it here undid that every time (Maya's bar)
            nid.GFxActionSkillPortrait = hud
            _log(f"HUD action-skill art -> {hud._path_name()} on {nid.Name} [{why}]")


def _is_hud_movie(m) -> bool:
    try:
        return m is not None and m.Name == HUD_AA_MOVIE
    except Exception:  # noqa: BLE001
        return False


HUD_SCAN_EVERY = 10.0


def _hud_movie(force: bool = False):
    """His HUD action-skill movie: by its remembered path, else one SwfMovie scan (every movie in memory: a hitch), at
    most every HUD_SCAN_EVERY s while it is not resident (2026-10-11 audit: a find_all per registration)."""
    import time as _t
    path = _paths.get("hud_movie")
    if path:
        m = _find("SwfMovie", path)
        if m is not None:
            return m
    now = _t.monotonic()
    if now < _paths["hud_scan_at"] and not force:
        return None
    _paths["hud_scan_at"] = now + HUD_SCAN_EVERY
    m = next((m for m in unrealsdk.find_all("SwfMovie") if m.Name == HUD_AA_MOVIE), None)
    _paths["hud_movie"] = m._path_name() if m is not None else None
    return m


COOLDOWN_ATTRIBUTE = "WilhelmCopy_GD_Tulip_Mechromancer_Skills.Action.Cooldown_DeathTrap"   # 42 s (the build)
COOLDOWN_POOL = "Pool_WilhelmCoolDown"


def apply_cooldown(why: str = "") -> None:
    """His own action-skill cooldown pool. His class is built from Gaige's, whose SkillCooldownPoolDefinition is her
    Pool_DeathTrapCoolDown (max = her Cooldown_DeathTrap, 60 s): his class gets a copy whose max reads his attribute
    (TPS's 42 s), and Gaige's stays hers (the Jack mod's _ensure_cooldown_pool). Never at import (constructing then
    crashed the Jack mod's launch, "mislinked"); after his package loads and at every registration."""
    if _too_early(why):
        return
    cd = class_def()
    attr = _find("InventoryAttributeDefinition", COOLDOWN_ATTRIBUTE)
    if cd is None or attr is None:
        return
    try:
        cur = cd.SkillCooldownPoolDefinition
        if cur is not None and cur.Name == COOLDOWN_POOL and cur.BaseMaxValue.BaseValueAttribute == attr:
            return
        template = cur if cur is not None and cur.Name != COOLDOWN_POOL else None
        pool = _object("ResourcePoolDefinition", COOLDOWN_POOL, template)
        base = pool.BaseMaxValue
        base.BaseValueAttribute = attr
        pool.BaseMaxValue = base
        cd.SkillCooldownPoolDefinition = pool
        _log(f"action-skill cooldown pool -> {pool._path_name()} (max from {attr.Name}) [{why}]")
    except Exception:  # noqa: BLE001
        _log_once("cooldown-fail", "his cooldown pool failed: " + traceback.format_exc().splitlines()[-1])


def _apply_art(name_id, why: str) -> None:
    """His icons and portrait on his name id, from GD_Wilhelm_UI in DLC/Wilhelm (by path); Gaige's stay where the
    package is missing. Never at import: packages loaded during mod init race the engine's startup linking (the Jack
    mod's "mislinked" crashes), so the art waits for the first roster read or level start (the Zane mod's _apply_art)."""
    if _too_early(why) or name_id is None:
        return
    cur = name_id.CharacterIconSwfMovie
    if cur is not None and cur._path_name() == ART["CharacterIconSwfMovie"]:
        return
    if _find("SwfMovie", ART["CharacterIconSwfMovie"]) is None:
        if not os.path.exists(UI_FILE):
            _log_once("no-art", f"{UI_FILE} missing: Gaige's icons stand in (tools/wilhelm_ui.py --install)")
            return
        try:
            unrealsdk.load_package(UI_FILE)
        except Exception as e:  # noqa: BLE001
            _log_once("art-load", f"loading GD_Wilhelm_UI failed: {e}")
            return
    done = []
    for prop, path in ART.items():
        movie = _find("SwfMovie", path)
        if movie is not None:
            setattr(name_id, prop, movie)
            done.append(prop)
    _log_once("art", f"Wilhelm's roster art: {', '.join(done) or 'none found'}")


def apply_art(why: str) -> None:
    """His roster art on both his name ids as soon as packages may load (his package's load at the first frame or the
    main menu): registration happens at import with Gaige's art, and the main menu's player list and class icon were
    drawn before the first roster read / level start put his on (2026-10-11 log: art 4 s after the menu)."""
    try:
        for nid in (_find("PlayerNameIdentifierDefinition", f"{PACKAGE}.{NAME_ID}"), boost_name_id()):
            _apply_art(nid, why)
    except Exception:  # noqa: BLE001
        _log_once("art-early", f"roster art [{why}] failed: " + traceback.format_exc().splitlines()[-1])


def icons_report(pc=None) -> list:
    """`enforcer icons`: every place the menus take his class icon / portrait from, as the script reads it
    (PlayerNameIdentifierDefinition.GetCharacterIconSwfMoviePath / GetPortraitSwfMoviePath, the player's PRI, his
    class), and whether each movie's image is resident."""
    out = []

    def movie(m) -> str:
        if m is None:
            return "None"
        try:
            refs = [r._path_name() if r is not None else None for r in m.References]
        except Exception:  # noqa: BLE001
            refs = "?"
        return f"{m._path_name()} (images {refs})"

    for nid in (_find("PlayerNameIdentifierDefinition", f"{PACKAGE}.{NAME_ID}"), boost_name_id()):
        if nid is None:
            continue
        try:
            out.append(f"{nid.Name}: icon {movie(nid.CharacterIconSwfMovie)} -> {nid.GetCharacterIconSwfMoviePath()!r}; "
                       f"co-op {movie(nid.CoopCharacterIconSwfMovie)}; portrait {movie(nid.StatusMenuGFxPortrait)} -> "
                       f"{nid.GetPortraitSwfMoviePath()!r}")
        except Exception:  # noqa: BLE001
            out.append(f"{nid.Name}: " + traceback.format_exc().splitlines()[-1])
    cd = class_def()
    if cd is not None:
        out.append(f"{CLASS_DEF}.CharacterNameId -> {cd.CharacterNameId._path_name() if cd.CharacterNameId else None}")
    if pc is not None:
        try:
            pri = pc.PlayerReplicationInfo
            nid = pri.CharacterNameIdDef if pri is not None else None
            out.append(f"your PRI's name id {nid._path_name() if nid is not None else None}"
                       + (f" -> icon {nid.GetCharacterIconSwfMoviePath()!r}" if nid is not None else ""))
            klass = pc.PlayerClass
            out.append(f"your class {klass._path_name() if klass is not None else None} -> portrait "
                       f"{movie(klass.CharacterNameId.StatusMenuGFxPortrait) if klass is not None and klass.CharacterNameId else None}")
        except Exception:  # noqa: BLE001
            out.append("player: " + traceback.format_exc().splitlines()[-1])
    for leaf in ART.values():
        tex = _find("Texture2D", f"{leaf}_I1")
        out.append(f"{leaf}_I1: {'resident' if tex is not None else 'NOT resident'}")
    return out


def class_def():
    return _find("PlayerClassDefinition", f"{PACKAGE}.{CLASS_DEF}")


def our_class(cd) -> bool:
    return cd is not None and cd.Name == CLASS_DEF and cd.Outer is not None and cd.Outer.Name == PACKAGE


_tick_memo = [None, False]      # (the controller body's PlayerTick is running for, its answer): that call only


def tick_memo(pc, his: bool) -> None:
    """body._tick: is_wilhelm's answer for its controller while its frame parts run (set, then cleared: never kept
    across frames)."""
    _tick_memo[0], _tick_memo[1] = pc, his


def is_wilhelm(controller_or_pawn) -> bool:
    """The controller's or pawn's player is Wilhelm (their replicated name id says so)."""
    if controller_or_pawn is None:
        return False
    if controller_or_pawn is _tick_memo[0]:
        return _tick_memo[1]
    for get in (lambda: controller_or_pawn.PlayerReplicationInfo, lambda: controller_or_pawn.Pawn.PlayerReplicationInfo):
        try:
            pri = get()
            name_id = pri.CharacterNameIdDef if pri is not None else None
        except Exception:  # noqa: BLE001
            continue
        if name_id is not None and str(name_id.CharacterName) in NAMES:
            return True
    return False


# Shared roster order (all our character mods, 2026-10-07): normal tiles 6..15 (Wilhelm 8); BL2's level 30 tiles
# (GD_Level30Character, 6..11) moved up by 100; our level 30 tiles at 112 + order (Wilhelm's would be 114).
LEVEL30_PACKAGE = "GD_Level30Character"
LEVEL30_SHIFT = 100


def _shift_vanilla_boosts(g) -> None:
    """BL2's level 30 tiles after every normal tile; idempotent, at every registration."""
    for n in g.PlayerNameIdentifiers:
        try:
            if n is None or n.UISortOrder >= LEVEL30_SHIFT:
                continue
            top = n
            while top.Outer is not None:
                top = top.Outer
            if top.Name == LEVEL30_PACKAGE:
                n.UISortOrder = n.UISortOrder + LEVEL30_SHIFT
        except Exception:  # noqa: BLE001
            continue


def _his_name_id(g):
    return next((n for n in g.PlayerNameIdentifiers if n is not None and n.Name == NAME_ID), None)


def _append_once(arr, obj) -> None:
    """Appended unless an entry of that name is there: a re-enable of the mod re-registers into the same lists."""
    if not any(x is not None and x.Name == obj.Name for x in arr):
        arr.append(obj)


def register(why: str = "") -> None:
    """Wilhelm on the roster. Idempotent: returns at once when his name id is already in the live roster. Never while
    his files are missing (files_ready)."""
    _state["wanted"] = True                 # the mod is on: the DLC pass hook may register him (after_dlc_pass)
    if not files_ready():
        return
    g, dlc = _globals(), _dlc_manager()
    if g is not None and _his_name_id(g) is None:
        g = _globals(rescan=True)           # the cached one may be the previous level's, not yet collected
    if g is None or dlc is None:
        _log_once("no-globals", "WillowGlobals / the DLC manager not found: Wilhelm is not on the roster yet")
        return
    gpath = globals_path()
    if _state.get("shifted") != gpath:          # once per WillowGlobals (a walk of every entry's outers)
        _shift_vanilla_boosts(g)
        _state["shifted"] = gpath
    existing = _his_name_id(g)
    if existing is not None:
        _keep_class(class_def())
        _card(existing)
        _apply_art(existing, why)
        apply_hud_art(existing, why)
        apply_cooldown(why)
        _register_boost(g, existing, why)       # the DLC's objects can arrive after the first registration
        _apply_art(boost_name_id(), why)
        _state["registered"] = True
        return
    simulated = why == "import" and late_flags() is not None
    if simulated:
        gaige_class = gaige_profile = None          # the repro switch: as if her DLC were not installed yet
    else:
        gaige_class = _gaige("PlayerClassDefinition", GAIGE_CLASS)
        gaige_profile = _gaige("PlayerSaveGame", GAIGE_PROFILE)
    gaige_name = gaige_class.CharacterNameId if gaige_class is not None else None
    gaige_class_id = gaige_name.CharacterClassId if gaige_name is not None else None
    if None in (gaige_class, gaige_profile, gaige_name, gaige_class_id):
        # Gaige's objects are in Tulip_Startup_SF, loaded by BL2's DLC install, which can finish after our import
        # (owners included: 2026-10-13). Every install pass of the startup sequence ends before the main menu's
        # default save load (module notes): the pass's POST (after_dlc_pass) and the default-save hook register him
        # then. His package definition needs nothing of hers and goes on now, so that pass mounts his packs.
        _log_once(f"no-gaige:{why}", f"Gaige's class objects not resident ({GAIGE_CLASS}, {GAIGE_PROFILE}): Wilhelm "
                                     f"not registered [{why}]" + (" (simulated: enforcer_late_tulip.txt)" if simulated
                                                                  else "") + "; retried after the DLC install pass")
        if not (simulated and "nodef" in late_flags()):
            register_package_def(why)
        return

    package_def = _package_def()

    character_def = _object("DownloadableCharacterDefinition", CHARACTER_DEF)
    character_def.PackageDef = package_def
    character_def.ContentId = 1
    character_def.LicenseMask = 1
    character_def.ContentDisplayName = "Wilhelm"

    class_id = _object("PlayerClassIdentifierDefinition", CLASS_ID, gaige_class_id)
    class_id.ClassName = "Enforcer"
    class_id.LocalizedClassName = "ENFORCER"
    class_id.LocalizedClassNameNonCaps = "Enforcer"
    class_id.StatPlayerFirstSkillPoint = "STAT_PLAYER_FIRST_SKILL_POINT_CLASS_ENFORCER"
    class_id.DlcCharacterDef = character_def

    # Gaige's name id as the template: her portrait, icons and action-skill HUD wiring come along (placeholders)
    name_id = _object("PlayerNameIdentifierDefinition", NAME_ID, gaige_name)
    name_id.CharacterName = CHARACTER_NAME
    name_id.LocalizedCharacterName = CHARACTER_NAME
    name_id.LocalizedCharacterDescription = ("Wilhelm, the Enforcer: a mercenary who keeps upgrading himself with "
                                             "cybernetics, flanked by his drones Wolf and Saint. (In development: "
                                             "his skill tree is in, most skills not working yet.)")
    _card(name_id)
    name_id.XlastCharacterIdOffset = 8
    name_id.UISortOrder = 8
    name_id.CharacterClassId = class_id
    name_id.DlcCharDef = character_def
    _apply_art(name_id, why)
    apply_hud_art(name_id, why)
    apply_cooldown(why)

    cd = _object("PlayerClassDefinition", CLASS_DEF, gaige_class)
    cd.CharacterNameId = name_id
    _keep_class(cd)

    profile = _object("PlayerSaveGame", SAVE_GAME, gaige_profile)
    profile.PlayerClassDefinition = cd
    profile.bIsDlcPlayerClass = True
    profile.DLCPlayerClassPackageId = PACKAGE_DEF_ID
    try:
        ui = profile.UIPreferences
        ui.CharacterName = CHARACTER_NAME
        profile.UIPreferences = ui
    except Exception:  # noqa: BLE001
        pass
    name_id.DefaultSaveGame = profile

    _append_once(g.PlayerClassIdentifiers, class_id)
    _append_once(g.PlayerNameIdentifiers, name_id)
    _append_once(dlc.ContentPackages, package_def)
    _append_once(dlc.AllContent, character_def)
    _append_once(dlc.Characters, character_def)
    _register_boost(g, name_id, why)
    _log(f"registered Wilhelm (package id {PACKAGE_DEF_ID}, {CLASS_DEF} from CharClass_Mechromancer)"
         + (f" [{why}]" if why else ""))
    _state["registered"] = True
    # his DLC folder's audio is mounted per registered package definition (DLCName "Wilhelm"): only now can its
    # install map his packs (audio.py), and only after that may his package make its banks (package.py)
    from . import package
    package.after_registration(why)


_boost_state = {"logged": ""}


def boost_name_id():
    return _find("PlayerNameIdentifierDefinition", f"{PACKAGE}.{BOOST_NAME_ID}")


# His level 30 profile's class mod (2026-10-10): Gaige's would do nothing on him, so its entry becomes one of his (the
# Jack mod's _BOOST_CLASS_MOD: the definition fields; the part slots stay the generic BL2 class-mod parts both use). His
# objects are in GD_Wilhelm_SF, which loads after the first registration, so until they are resident Gaige's entry stays
# and later registrations retry; a new boosted character made before that (final=True) gets none rather than hers.
BOOST_CLASS_MOD = {
    "ItemDefinition": ("ClassModDefinition", "GD_Wilhelm_ClassMods.A_Item_Enforcer.ClassMod_Enforcer_Fighter"),
    "BalanceDefinition": ("ClassModBalanceDefinition",
                          "GD_Wilhelm_ItemGrades.ClassMods.BalDef_ClassMod_Enforcer_02_Uncommon"),
    "ManufacturerDefinition": ("ManufacturerDefinition", "GD_Manufacturers.Manufacturers.Hyperion"),
    "PrefixItemNamePartDefinition": ("ItemNamePartDefinition",
                                     "GD_Wilhelm_ClassMods.Prefix_Enforcer.Prefix_Fighter_01_Turbo-Fighter"),
}


def boost_class_mod(prof, final: bool = False) -> None:
    if prof is None:
        return
    items = prof.ItemData
    idx = None
    for i in range(len(items)):
        try:
            d = items[i].DefinitionData.ItemDefinition
            if d is not None and "ClassMod" in d._path_name():
                idx = i
                break
        except Exception:  # noqa: BLE001
            continue
    if idx is None:
        return
    resolved = {field: _find(cls, path) for field, (cls, path) in BOOST_CLASS_MOD.items()}
    if all(v is not None for v in resolved.values()):
        entry = items[idx]
        dd = entry.DefinitionData
        if dd.ItemDefinition == resolved["ItemDefinition"]:
            return
        for field, value in resolved.items():
            setattr(dd, field, value)
        entry.DefinitionData = dd
        items[idx] = entry
        _log("boost: his level 30 profile wears his class mod (Turbo-Fighter)")
    elif final and "GD_Wilhelm_ClassMods" not in items[idx].DefinitionData.ItemDefinition._path_name():
        del items[idx]
        _log("boost: his class mods are not resident; the level 30 profile has no class mod")


def _package_def():
    package_def = _object("DownloadablePackageDefinition", PACKAGE_DEF)
    package_def.PackageId = PACKAGE_DEF_ID
    package_def.PackageMask = 1
    package_def.PackageDisplayName = "Wilhelm"
    package_def.DLCName = "Wilhelm"
    package_def.SeasonPassId = 0
    return package_def


def _live_dlc_manager():
    """The live DLC manager even before any DLC character is installed (_dlc_manager wants one in Characters and can
    hand back the class default then)."""
    dlc = _dlc_manager()
    try:
        if dlc is not None and not dlc.Name.startswith("Default__"):
            return dlc
        return next((m for m in unrealsdk.find_all("WillowDownloadableContentManager")
                     if not m.Name.startswith("Default__")), None)
    except Exception:  # noqa: BLE001
        return None


def package_def_registered() -> bool:
    """His package definition is on the DLC manager's list (what the engine mounts DLC audio from)."""
    dlc = _live_dlc_manager()
    try:
        return dlc is not None and any(p is not None and p.Name == PACKAGE_DEF for p in dlc.ContentPackages)
    except Exception:  # noqa: BLE001
        return False


def register_package_def(why: str) -> None:
    """Package definition 28 alone, before Gaige's objects exist (late Tulip install, 2026-10-13): the DLC install pass
    that installs our folder then mounts his packs as on a normal launch. The roster entries follow at the full
    registration (the same object: _append_once). Construction and an append, as the import registration always did."""
    dlc = _live_dlc_manager()
    if dlc is None:
        _log_once("no-dlc-manager", f"the DLC manager is not there yet [{why}]: his package definition waits")
        return
    try:
        if package_def_registered():
            return
        _append_once(dlc.ContentPackages, _package_def())
        _log(f"package definition {PACKAGE_DEF_ID} registered ahead of Gaige's objects [{why}] (his audio can mount at "
             f"the DLC pass)")
    except Exception:  # noqa: BLE001
        _log("package definition: " + traceback.format_exc().splitlines()[-1])


def after_dlc_pass() -> None:
    """audio.py's always-on InstallAllDLC POST: the earliest point at which a late Tulip install has put Gaige's objects
    in (before the main menu's default save load). Only while the mod is on and he is not registered yet."""
    if not _state.get("wanted") or _state["registered"]:
        return
    flags = late_flags()
    if flags is not None and "nopass" in flags:
        _log("DLC install pass: registration skipped (enforcer_late_tulip.txt: nopass)")
        return
    safe_register(DLC_PASS_WHY)


def _register_boost(g, name_id, why: str) -> None:
    """The level 30 entry beside his (idempotent; quiet while the Fight for Sanctuary objects are not resident)."""
    existing = next((n for n in g.PlayerNameIdentifiers if n is not None and n.Name == BOOST_NAME_ID), None)
    if existing is not None:
        existing.UISortOrder = BOOST_UI_SORT_ORDER
        boost_class_mod(existing.DefaultSaveGame)          # his class mods may have loaded since
        return
    template_id = _find("PlayerNameIdentifierDefinition", BOOST_TEMPLATE_NAME_ID)
    template_prof = _find("PlayerSaveGame", BOOST_TEMPLATE_PROFILE)
    dlc_char_def = _find("DownloadableCharacterDefinition", BOOST_DLC_CHAR_DEF)
    cd = class_def()
    if None in (template_id, template_prof, dlc_char_def, cd):
        if _boost_state["logged"] != "absent":
            _boost_state["logged"] = "absent"
            diag("boost: the Fight for Sanctuary level 30 profiles are not resident (yet): no level 30 Wilhelm")
        return
    prof = _object("PlayerSaveGame", BOOST_SAVE_GAME, template_prof)
    prof.PlayerClassDefinition = cd
    prof.DLCPlayerClassPackageId = PACKAGE_DEF_ID
    prof.bIsDlcPlayerClass = True
    try:
        ui = prof.UIPreferences
        ui.CharacterName = CHARACTER_NAME
        prof.UIPreferences = ui
    except Exception:  # noqa: BLE001
        pass
    boost_class_mod(prof)
    name30 = _object("PlayerNameIdentifierDefinition", BOOST_NAME_ID, template_id)
    copied = 0
    for prop in dir(name_id):                  # his texts, icons, portrait and HUD wiring, as on his own entry
        if prop.startswith(("GFxActionSkill", "Scaleform", "Localized", "CharacterIcon", "CoopCharacterIcon",
                            "StatusMenuGFx", "PlayerRegistrationPortrait", "CharacterSelectionGFx",
                            "XlastCharacterIdOffset", "Card")):
            try:
                setattr(name30, prop, getattr(name_id, prop))
                copied += 1
            except Exception:  # noqa: BLE001
                pass
    name30.CharacterName = BOOST_CHARACTER_NAME
    name30.CharacterClassId = name_id.CharacterClassId
    name30.UISortOrder = BOOST_UI_SORT_ORDER
    name30.bShouldOwnDLCToBeVisible = True
    name30.DlcCharDef = dlc_char_def
    name30.DefaultSaveGame = prof
    g.PlayerNameIdentifiers.append(name30)
    if _boost_state["logged"] != "on":
        _boost_state["logged"] = "on"
        _log(f"boost: level 30 Wilhelm registered ({copied} name-id properties mirrored, profile level {prof.ExpLevel}, "
             f"{len(prof.ItemData)} items, {len(prof.WeaponData)} weapons)" + (f" [{why}]" if why else ""))


def registered() -> bool:
    return _state["registered"]


# his select-screen card, TPS's own values (GD_PlayerNameId.Enforcer as cooked; TPS's localization has no override):
# the template is Gaige's name id, so without these the card read "Action Skill: Deathtrap" (user, 2026-10-06)
CARD = {"LocalizedActionSkillDescription": "Wolf and Saint",
        "LocalizedPreferredWeaponDescription": "Cyber warrior with air support."}


def _card(name_id) -> None:
    for prop, text in CARD.items():
        if getattr(name_id, prop) != text:
            setattr(name_id, prop, text)


def _keep_class(cd) -> None:
    """His class on his own pawn archetype (re-asserted: construct_object over an existing object reinitialises it,
    the Jack mod's lesson)."""
    if cd is not None and cd.PawnArchetypePath != PAWN_ARCHETYPE:
        old = cd.PawnArchetypePath
        cd.PawnArchetypePath = PAWN_ARCHETYPE
        _log(f"{CLASS_DEF}.PawnArchetypePath -> {PAWN_ARCHETYPE} (was {old})")
    if cd is not None and cd.SkillTreePath != SKILL_TREE:
        old = cd.SkillTreePath
        cd.SkillTreePath = SKILL_TREE
        _log(f"{CLASS_DEF}.SkillTreePath -> {SKILL_TREE} (was {old})")
    from . import cybercommando, menucam
    cybercommando.keep_cooldown(cd)
    cybercommando.keep_injured_override(cd)
    menucam.keep_class(cd)


def safe_register(why: str) -> None:
    try:
        register(why)
    except Exception:  # noqa: BLE001
        _log("registration failed: " + traceback.format_exc())


def unregister(why: str) -> str:
    """The mod turned off in MODS (2026-10-11): his two tiles leave the roster. His package definition, class id and
    DLC entries stay (a save records package id 28 and the game hangs loading a save no PackageDef claims), and nothing
    is removed while he is the one being played (his pawn and menus read his name id). The re-registration hooks are
    off with the mod; turning it on again registers him through the same objects (_append_once)."""
    _state["wanted"] = False                # the always-on DLC pass hook leaves him off too
    try:
        from mods_base import get_pc
        pc = get_pc()
        if pc is not None and is_wilhelm(pc):
            return "roster: he is being played, his tiles stay until the next launch"
        g = _globals()
        if g is None:
            return "roster: no WillowGlobals"
        ours = (NAME_ID, BOOST_NAME_ID)
        keep = [n for n in g.PlayerNameIdentifiers if n is None or n.Name not in ours]
        removed = len(g.PlayerNameIdentifiers) - len(keep)
        if removed:
            g.PlayerNameIdentifiers = keep
        _state["registered"] = False
        return f"roster: {removed} tile(s) of his unregistered ({why})"
    except Exception:  # noqa: BLE001
        return "roster: unregistering failed: " + traceback.format_exc().splitlines()[-1]


# --- licensing: yes for his own objects, untouched for everyone else's ----------------------------------------------
def _ours(obj) -> bool:
    return obj is not None and obj.Name in OURS


@hook("WillowGame.DownloadableCharacterDefinition:CanPlayAs", Type.PRE)
def _can_play_as(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(obj) else None


@hook("WillowGame.DownloadableContentDefinition:IsLicensed", Type.PRE)
def _is_licensed(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(obj) else None


@hook("WillowGame.DownloadableContentDefinition:IsInstalled", Type.PRE)
def _is_installed(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(obj) else None


@hook("WillowGame.DownloadableContentDefinition:CanConsume", Type.PRE)
def _can_consume(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(obj) else None


@hook("WillowGame.WillowDownloadableContentManager:IsPackageFullyLicensed", Type.PRE)
def _package_licensed(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(args.DownloadablePackageDef) else None


@hook("WillowGame.WillowDownloadableContentManager:IsPackageFullyInstalled", Type.PRE)
def _package_installed(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(args.DownloadablePackageDef) else None


@hook("WillowGame.WillowDownloadableContentManager:IsContentLicensed", Type.PRE)
def _content_licensed(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(args.DownloadableContentDef) else None


@hook("WillowGame.WillowDownloadableContentManager:IsContentInstalled", Type.PRE)
def _content_installed(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(args.DownloadableContentDef) else None


@hook("WillowGame.CharacterSelectionReduxGFxMovie:GetHasPurchaseInfoForDlc", Type.PRE)
def _has_purchase_info(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    return (Block, True) if _ours(args.DlcDef) else None


# --- saves ----------------------------------------------------------------------------------------------------------
@hook("WillowGame.WillowGlobals:GetDefaultPlayerSaveGame", Type.PRE)
def _default_save(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """A new Wilhelm: the native lookup does not resolve a runtime name id's DefaultSaveGame."""
    leaf = {CHARACTER_NAME: SAVE_GAME, BOOST_CHARACTER_NAME: BOOST_SAVE_GAME}.get(str(args.CharacterName))
    if leaf is not None:
        save = _find("PlayerSaveGame", f"{PACKAGE}.{leaf}")
        if save is not None:
            if leaf == BOOST_SAVE_GAME:
                try:
                    boost_class_mod(save, final=True)      # his, or none: never Gaige's
                except Exception:  # noqa: BLE001
                    _log("boost class mod: " + traceback.format_exc().splitlines()[-1])
            return Block, save
    return None


@hook("WillowGame.WillowPlayerController:PlayerIsLicensedToSaveGame", Type.PRE)
def _licensed_to_save(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """Else ClientApplySaveGame falls back to the default class."""
    save = args.SaveGame
    if save is not None and save.PlayerClassDefinition is not None and save.PlayerClassDefinition.Name == CLASS_DEF:
        return Block, True
    return None


@hook("WillowGame.WillowGFxMenuHelperSaveGame:LoadSelectedCharacter", Type.PRE)
def _clear_unloaded_flag(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The first "unloaded DLC" gate: the save list marks a DLC character whose package is not on disk."""
    try:
        from . import customs
        customs.forget_new_picks("an existing character was chosen")
    except Exception:  # noqa: BLE001
        pass
    safe_register("load selected character")
    try:
        idx, saves = obj.CurrentSelection, obj.SaveGames
        if 0 <= idx < len(saves):
            entry = saves[idx]
            if entry.bIsUnloadedDlcCharacter and CLASS_DEF in str(entry.PlayerClassDefName):
                entry.bIsUnloadedDlcCharacter = False
                saves[idx] = entry
    except Exception:  # noqa: BLE001
        _log("clearing the unloaded-DLC flag failed: " + traceback.format_exc().splitlines()[-1])


def _his_unloaded_save(pc, save) -> tuple:
    """(save file name, evidence) when an unloaded-DLC load result is a save of his: the save's DLC package id (28), or
    the save manager's record of the file it read (its class name). ("", "") when nothing says so."""
    evidence = ""
    try:
        if save is not None and int(save.DLCPlayerClassPackageId) == PACKAGE_DEF_ID:
            evidence = f"DLCPlayerClassPackageId {PACKAGE_DEF_ID}"
    except Exception:  # noqa: BLE001
        pass
    path = ""
    try:
        mgr = _globals().GetWillowSaveGameManager()
        for info in (mgr.PendingLoadInfo.CharacterData, mgr.LastLoadedSaveGameData):
            if CLASS_DEF in str(info.PlayerClassDefName):
                evidence = evidence or f"class {info.PlayerClassDefName}"
                path = path or str(info.FilePath)
    except Exception:  # noqa: BLE001
        pass
    name = ""
    try:
        if save is not None and int(save.SaveGameId) > 0:
            name = str(pc.GetSaveGameNameFromid(int(save.SaveGameId)))
    except Exception:  # noqa: BLE001
        pass
    if not name:
        try:
            name = str(pc.GetSaveGameNameFromid(int(pc.GetProfileSettingInt(116, False))))     # WPS_LastSavedId
        except Exception:  # noqa: BLE001
            name = path.replace("/", "\\").rsplit("\\", 1)[-1] if path else ""
    return (name, evidence) if evidence and name else ("", evidence)


def resume_his_save() -> bool:
    """setup.activate: the save of his the menu could not load at startup (his files were being built) is loaded now,
    as the Load Character menu does (LoadGame by file name: the menu and his stand-in refresh through the engine's own
    save-loaded delegates). True when a load was started."""
    name = _state.pop("resume_save", None)
    if not name:
        return False
    try:
        from mods_base import get_pc
        pc = get_pc()
        try:                     # the player loaded a saved character meanwhile (not the stand-in default): theirs stays
            cur = _globals().GetWillowSaveGameManager().GetCachedPlayerSaveGame(pc.GetMyControllerId())
            if cur is not None and int(cur.SaveGameId) > 0:
                _log(f"his save {name} not loaded again: the player chose save {int(cur.SaveGameId)} meanwhile")
                return False
        except Exception:  # noqa: BLE001
            pass
        res = pc.LoadGame(name, None, True)
        _log(f"his save {name} loaded again after the activation ({res})")
        return True
    except Exception:  # noqa: BLE001
        _log(f"loading his save {name} again failed: " + traceback.format_exc().splitlines()[-1])
        return False


@hook("WillowGame.WillowPlayerController:FinishSaveGameLoad", Type.PRE)
def _fix_load_result(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """The second gate: the load arrives as LGR_UnloadedDLCFailure (4). A by-value param: Block and re-invoke with it
    fixed (a changed arg alone does not reach the running call); the menu's stand-in refresh was decided on the bad
    result, so force it too (the Jack mod's measured fix). His package is loaded here (the one safe place to load
    before his session, the Jack mod's rule) and his head and skin go into the save's slots (customs.on_save_load)."""
    try:
        save = args.SaveGame
        # (2026-10-12) Re-sending an unloaded save of his as LoadResult 0 while his files were still being built
        # froze BL2 on "Loading default character" twice: removed. That case (his save last played during a fresh
        # build) only follows an uninstall; BL2's own one-time "Unloadable Save Data" popup is the safe outcome.
        if save is not None:
            from . import classmods
            classmods.fix_saved_makers(save)       # his Tubby COMs' maker (any class's save can hold them)
        if save is not None and our_class(save.PlayerClassDefinition):
            from . import classmods, customs
            customs.on_save_load(save)
            classmods.ensure_materials("Wilhelm save load")     # before the stand-in that shows his class mod
        if save is not None and our_class(save.PlayerClassDefinition) and int(args.LoadResult) == 4:
            args.LoadResult = 1
            args.bShouldRefreshStandIn = True
            _log("Wilhelm save: unloaded-DLC result cleared")
            return Block, func(args)
    except Exception:  # noqa: BLE001
        _log("fixing the load result failed: " + traceback.format_exc().splitlines()[-1])
    return None


# --- re-registration: WillowGlobals is rebuilt on level transitions ---------------------------------------------------
@hook("WillowGame.WillowGlobals:GetUISortedValidPlayerNameIdentifiers", Type.PRE)
def _before_roster_read(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        from . import setup
        setup.poll()            # files built this launch: activated before the character select reads the roster
    except Exception:  # noqa: BLE001
        _log("roster read setup poll: " + traceback.format_exc().splitlines()[-1])
    safe_register("roster read")


_epoch = [0]


def map_epoch() -> int:
    """Counts level starts: once-per-map work (audio.bind_once) compares against it."""
    return _epoch[0]


@hook("Engine.WorldInfo:NotifyMatchStarted", Type.PRE)
def _on_level_start(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _epoch[0] += 1
    safe_register("level start")


@hook("WillowGame.CharacterSelectionReduxGFxMovie:UpdatePlayerSaveGameFromSelectedCharacter", Type.PRE)
def _before_select_switch(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    safe_register("character select")


@hook("WillowGame.WillowPlayerController:ConditionalLoadDefaultSaveGame", Type.PRE, hook_identifier="enforcer_register_default_save")
def _before_default_save(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The main menu's load of the last-played save (StartupLoadLastSaveGame -> LoadLastSavedSaveGame -> this, which
    reads profile setting 116 and calls LoadGame; decompiled 2026-10-12). Gaige's objects can arrive with a DLC install
    pass after our import (owners of her pack included), and in 0.9.0 nothing of ours ran between that pass and this
    load: BL2's "Unloadable Save Data" popup at every launch while his save was the last played (tester), then he
    registered at the first roster read and "loads fine". The DLC pass's POST (after_dlc_pass) normally registers him
    first; this is the last safe point. The call itself runs untouched (a no-op when he is registered already)."""
    if not _state["registered"]:
        safe_register(DEFAULT_SAVE_WHY)
    if not _state["registered"]:
        _log("the main menu's default save load came before Wilhelm could be registered: a save of his last played "
             "shows BL2's Unloadable Save Data popup this launch")
        return
    _customs_before_save_read("the main menu's default save")


def _customs_before_save_read(why: str) -> None:
    """His head / skin definitions (GD_Wilhelm_Customs) resident before a save of his is read: a save's slots are
    resolved by path as it is read, so a head or skin of his whose definition was not loaded yet came back None, and
    customs.on_save_load put his default in its place. The main menu showed him in his default look after every restart
    until another character was picked and he was picked again, or the game started (both read the save again, with
    the package loaded by then; 0.9.2.1 report, 2026-10-14). Loaded at save load before; now before the read."""
    try:
        from . import customs, package
        if customs.customs_loaded():
            return
        if package.ensure_loaded(why):
            customs.ensure_customs_package(why)
    except Exception:  # noqa: BLE001
        _log("loading his head / skin definitions before the save failed: " + traceback.format_exc().splitlines()[-1])


HOOKS = [_can_play_as, _is_licensed, _is_installed, _can_consume, _package_licensed, _package_installed,
         _content_licensed, _content_installed, _has_purchase_info, _default_save, _licensed_to_save,
         _clear_unloaded_flag, _fix_load_result, _before_roster_read, _on_level_start, _before_select_switch,
         _before_default_save]
