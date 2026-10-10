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
whose package id no PackageDef has, so it never changes. Registration runs at import (the menu checks the last save
before any hook fires) and again before every roster read, level start and character-select switch (WillowGlobals is
rebuilt on level transitions). Hooks answer the licensing checks for his own objects only (matched by name), hand
out his default save, pass his save's licence check and clear the two "unloaded DLC" gates on loading his save.
"""
import os
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk import construct_object
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

TAG = "[Wilhelm]"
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
# a level 30 profile, built from Gaige's (her class mod dropped). Without the DLC's objects there is no boost.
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


DIAG_FILE = os.path.join(GAME_ROOT, "sdk_mods", "wilhelm_diag.log")


def diag(msg: str) -> None:
    """Into the SDK log AND sdk_mods/wilhelm_diag.log (appended and flushed at once): unrealsdk.log is rewritten at
    every launch and keeps nothing of a test run once the game is started again (2026-10-04)."""
    unrealsdk.logging.info(f"{TAG} {msg}")
    try:
        import time as _t
        with open(DIAG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"{_t.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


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


def _globals():
    """The live WillowGlobals: find_all also returns the class default, whose roster is a single bogus entry."""
    found = list(unrealsdk.find_all("WillowGlobals"))
    real = [g for g in found if len(g.PlayerNameIdentifiers) >= 4]
    return real[0] if real else (found[0] if found else None)


def _dlc_manager():
    found = list(unrealsdk.find_all("WillowDownloadableContentManager"))
    real = [m for m in found if len(m.Characters) >= 1]
    return real[0] if real else (found[0] if found else None)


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


HUD_AA_MOVIE = "AA-Wilhelm"      # TPS's UI_HUD_AAIcons.AA-Wilhelm (WilhelmCopy_UI_HUD_AAIcons in GD_Wilhelm_SF)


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


def apply_hud_art(name_id=None, why: str = "") -> None:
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
    hud = next((m for m in unrealsdk.find_all("SwfMovie") if m.Name == HUD_AA_MOVIE), None)
    if hud is None:
        if why != "import":
            _log_once("hud-missing", f"{HUD_AA_MOVIE} not resident ({why}): Gaige's HUD action-skill art stays")
        return
    for nid in ids:
        if nid.GFxActionSkillPortrait != hud:
            # the start clip is _bar_setup's (his meter); clearing it here undid that every time (Maya's bar)
            nid.GFxActionSkillPortrait = hud
            _log(f"HUD action-skill art -> {hud._path_name()} on {nid.Name} [{why}]")


COOLDOWN_ATTRIBUTE = "WilhelmCopy_GD_Tulip_Mechromancer_Skills.Action.Cooldown_DeathTrap"   # 42 s (the build)
COOLDOWN_POOL = "Pool_WilhelmCoolDown"


def apply_cooldown(why: str = "") -> None:
    """His own action-skill cooldown pool. His class is built from Gaige's, whose SkillCooldownPoolDefinition is her
    Pool_DeathTrapCoolDown (max = her Cooldown_DeathTrap, 60 s): his class gets a copy whose max reads his attribute
    (TPS's 42 s), and Gaige's stays hers (the Jack mod's _ensure_cooldown_pool). Never at import (constructing then
    crashed the Jack mod's launch, "mislinked"); after his package loads and at every registration."""
    if why == "import":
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
    if why == "import" or name_id is None:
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


def class_def():
    return _find("PlayerClassDefinition", f"{PACKAGE}.{CLASS_DEF}")


def our_class(cd) -> bool:
    return cd is not None and cd.Name == CLASS_DEF and cd.Outer is not None and cd.Outer.Name == PACKAGE


def is_wilhelm(controller_or_pawn) -> bool:
    """The controller's or pawn's player is Wilhelm (their replicated name id says so)."""
    if controller_or_pawn is None:
        return False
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


def register(why: str = "") -> None:
    """Wilhelm on the roster. Idempotent: returns at once when his name id is already in the live roster."""
    g, dlc = _globals(), _dlc_manager()
    if g is None or dlc is None:
        _log_once("no-globals", "WillowGlobals / the DLC manager not found: Wilhelm is not on the roster yet")
        return
    _shift_vanilla_boosts(g)
    existing = next((n for n in g.PlayerNameIdentifiers if n is not None and n.Name == NAME_ID), None)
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
    gaige_class = _gaige("PlayerClassDefinition", GAIGE_CLASS)
    gaige_profile = _gaige("PlayerSaveGame", GAIGE_PROFILE)
    gaige_name = gaige_class.CharacterNameId if gaige_class is not None else None
    gaige_class_id = gaige_name.CharacterClassId if gaige_name is not None else None
    if None in (gaige_class, gaige_profile, gaige_name, gaige_class_id):
        _log_once(f"no-gaige:{why}", f"Gaige's class objects not resident ({GAIGE_CLASS}, {GAIGE_PROFILE}): Wilhelm "
                                     f"not registered [{why}] (he needs the Mechromancer pack)")
        return

    package_def = _object("DownloadablePackageDefinition", PACKAGE_DEF)
    package_def.PackageId = PACKAGE_DEF_ID
    package_def.PackageMask = 1
    package_def.PackageDisplayName = "Wilhelm"
    package_def.DLCName = "Wilhelm"
    package_def.SeasonPassId = 0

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

    g.PlayerClassIdentifiers.append(class_id)
    g.PlayerNameIdentifiers.append(name_id)
    dlc.ContentPackages.append(package_def)
    dlc.AllContent.append(character_def)
    dlc.Characters.append(character_def)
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


def _register_boost(g, name_id, why: str) -> None:
    """The level 30 entry beside his (idempotent; quiet while the Fight for Sanctuary objects are not resident)."""
    existing = next((n for n in g.PlayerNameIdentifiers if n is not None and n.Name == BOOST_NAME_ID), None)
    if existing is not None:
        existing.UISortOrder = BOOST_UI_SORT_ORDER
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
    items = prof.ItemData                      # Gaige's class mod would do nothing on him
    for i in range(len(items)):
        try:
            d = items[i].DefinitionData.ItemDefinition
            if d is not None and "ClassMod" in d._path_name():
                del items[i]
                break
        except Exception:  # noqa: BLE001
            continue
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
    from . import cybercommando
    cybercommando.keep_cooldown(cd)
    cybercommando.keep_injured_override(cd)


def safe_register(why: str) -> None:
    try:
        register(why)
    except Exception:  # noqa: BLE001
        _log("registration failed: " + traceback.format_exc())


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


@hook("WillowGame.WillowPlayerController:FinishSaveGameLoad", Type.PRE)
def _fix_load_result(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """The second gate: the load arrives as LGR_UnloadedDLCFailure (4). A by-value param: Block and re-invoke with it
    fixed (a changed arg alone does not reach the running call); the menu's stand-in refresh was decided on the bad
    result, so force it too (the Jack mod's measured fix). His package is loaded here (the one safe place to load
    before his session, the Jack mod's rule) and his head and skin go into the save's slots (customs.on_save_load)."""
    try:
        save = args.SaveGame
        if save is not None and our_class(save.PlayerClassDefinition):
            from . import customs
            customs.on_save_load(save)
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
    safe_register("roster read")


@hook("Engine.WorldInfo:NotifyMatchStarted", Type.PRE)
def _on_level_start(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    safe_register("level start")


@hook("WillowGame.CharacterSelectionReduxGFxMovie:UpdatePlayerSaveGameFromSelectedCharacter", Type.PRE)
def _before_select_switch(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    safe_register("character select")


HOOKS = [_can_play_as, _is_licensed, _is_installed, _can_consume, _package_licensed, _package_installed,
         _content_licensed, _content_installed, _has_purchase_info, _default_save, _licensed_to_save,
         _clear_unloaded_flag, _fix_load_result, _before_roster_read, _on_level_start, _before_select_switch]
