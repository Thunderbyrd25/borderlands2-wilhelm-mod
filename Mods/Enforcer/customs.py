"""
His heads and skins through BL2's customization system, so the game puts his head and skin on him itself.

BL2's system (read off WillowGame; the Jack mod's customs.py, the Zane mod's): a CustomizationDefinition (name, type
Head/Skin, UsageFlags = a CustomizationUsage class per character, PackageName + CustomizationDataName = the data
object <PackageName>.<CustomizationDataName>, ProfileEntryID/Index = the unlock bit) is offered to a class whose
PlayerClassDefinition.EligibleUsage holds its usage; a save records the applied ones in
PlayerSaveGame.AppliedCustomizations (head in slot 0, skin in slot 4). The data: CustomizationData_Head.HeadMesh,
CustomizationData_Skin.BodyMaterial / HeadMaterial. All application is native.

His (tools/wilhelm_package.py, in GD_Wilhelm_SF): GD_DefaultCustoms_Wilhelm.Wilhelm.Head_Default "Wilhelm" (data
CD_Wilhelm_Head_Default.Default: his head) and .Skin_Default "Wilhelm's Battle Gear" (CD_Wilhelm_Skin_Default.Default:
his body and head instances), usage CustomizationUsage_ExtraPlayerE (the character mod ID registry), entry 300
(always unlocked). The engine loads a customization's package BY NAME when its data is not resident, and nothing of
his is loadable by name: the defaults' data lives in GD_Wilhelm_SF (resident, rooted), and every other head or skin
has a package of its own that ensure_data loads by path right before the engine asks for it (the Zane mod's route).
- registration: EligibleUsage of CharClass_Wilhelm = [ExtraPlayerE] (his list shows only his), the usage's display
  name "Wilhelm" (the item card's "<Name> Head Customization") unless another mod named it, his definitions in the
  customization manager's list, and his new-character save wearing his defaults;
- a Wilhelm save that recorded anything else (Gaige's, from a template) gets his defaults in those slots as it loads;
- a Wilhelm pawn still without his head / skin some seconds in is asked for them through its PRI.

His other 18 heads and 108 skins (tools/wilhelm_customs.py): CD_Wilhelm_<Head|Skin>_<X>_SF.upk each, and
GD_Wilhelm_Customs.upk with every definition, the unlock items and his reward pools, loaded by path at registration.
They unlock the way BL2's own do (customs_unlocks.json): his class id's CharacterCustomizations bind each BL2 reward key
to a pool of his (every key he has no cosmetic for gets a duplicate of his, never someone else's), his items join the
base game's SKU 0 asset libraries (a save keeps one left in the backpack), five skins go into the slot machines, and
what TPS shipped unlocked is unlocked for the profile. unlocks_tick re-checks it all every few seconds.
"""
import os
import time
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character, package

USAGE = "CustomizationUsage_ExtraPlayerE"
USAGE_NAME = "Wilhelm"
HEAD_DEF = "GD_DefaultCustoms_Wilhelm.Wilhelm.Head_Default"
SKIN_DEF = "GD_DefaultCustoms_Wilhelm.Wilhelm.Skin_Default"
OUR_DEFS = ("GD_DefaultCustoms_Wilhelm.", "GD_AllCustoms_Wilhelm.")     # the defaults, then every other head and skin
HEAD_SLOT, SKIN_SLOT = 0, 4        # PlayerSaveGame.AppliedCustomizations[5], by CustomizationType.PRICustomizationIndex
PAWN_GRACE = 8.0                   # seconds a new pawn is left to the engine before its customizations are asked for
RF_ROOTSET = 0x4000
_state = {"pawns": {}, "def_paths": None}


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{character.TAG} customs: {msg}")


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def defaults() -> tuple:
    return _find("CustomizationDefinition", HEAD_DEF), _find("CustomizationDefinition", SKIN_DEF)


def is_ours(d) -> bool:
    try:
        return d is not None and d._path_name().startswith(OUR_DEFS)
    except Exception:  # noqa: BLE001
        return False


def _manager():
    g = character._globals()
    try:
        return g.TheCustomizationManager if g is not None else None
    except Exception:  # noqa: BLE001
        return None


def our_definitions() -> list:
    """Every definition of his that is resident, rooted (until the manager lists them nothing else holds them). The
    paths are found once by a scan, then looked up by path (this runs at every registration)."""
    if not _state["def_paths"]:
        paths = []
        for d in unrealsdk.find_all("CustomizationDefinition"):
            try:
                if d is not None and is_ours(d):
                    if not int(d.ObjectFlags) & RF_ROOTSET:
                        d.ObjectFlags = int(d.ObjectFlags) | RF_ROOTSET
                    paths.append(d._path_name())
            except Exception:  # noqa: BLE001
                continue
        _state["def_paths"] = paths
        if paths:
            _log(f"{len(paths)} definitions of his")
    out = [_find("CustomizationDefinition", p) for p in _state["def_paths"]]
    return [d for d in out if d is not None]


def _set_slots(save, head, skin) -> list:
    """His default head / skin in every slot of `save` that holds none of his own; returns what was set. The array is
    fixed: the SDK reads it as a tuple and takes only a whole sequence back."""
    try:
        slots = list(save.AppliedCustomizations)
    except Exception:  # noqa: BLE001
        return []
    if len(slots) <= SKIN_SLOT:
        slots += [None] * (SKIN_SLOT + 1 - len(slots))
    changed = []
    for slot, d in ((HEAD_SLOT, head), (SKIN_SLOT, skin)):
        if d is not None and not is_ours(slots[slot]):
            changed.append(f"{d.Name} (was {slots[slot].Name if slots[slot] is not None else None})")
            slots[slot] = d
    if changed:
        save.AppliedCustomizations = tuple(slots)
    return changed


def ensure_data(d) -> bool:
    """The data of one of his customizations resident before the engine looks for it: the engine loads a
    customization's package BY NAME when its data is not in memory, and his load only by path
    (DLC/Wilhelm/Compat/Content/<PackageName>_SF.upk). The defaults' data lives in GD_Wilhelm_SF. False when it could
    not be made resident (its package not built yet, or missing): the engine's by-name load of it then crashes the
    game (2026-10-12, previewing a head still being built), so the caller must not let the request through."""
    if not is_ours(d):
        return True
    try:
        pkg, data = str(d.PackageName), str(d.CustomizationDataName)
    except Exception:  # noqa: BLE001
        return True
    cls = "CustomizationData_Skin" if "Skin" in d.Name else "CustomizationData_Head"
    if _find(cls, f"{pkg}.{data}") is not None:
        return True
    path = os.path.join(package.CONTENT, pkg + "_SF.upk")
    from . import assets
    if assets.pending(path):
        character._log_once(("building", pkg), f"customs: {pkg} is still being built: {d.CustomizationName} shows once it is")
        return False
    if not os.path.exists(path):
        character._log_once(("missing", pkg), f"customs: {path} missing: {d.CustomizationName} cannot show")
        return False
    t0 = time.perf_counter()
    try:
        unrealsdk.load_package(path)
    except Exception as e:  # noqa: BLE001
        _log(f"loading {pkg} failed: {e}")
        return False
    obj = _find(cls, f"{pkg}.{data}")
    if obj is not None:
        try:
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
        except Exception:  # noqa: BLE001
            pass
    _log(f"{d.CustomizationName}: {pkg} loaded in {1000 * (time.perf_counter() - t0):.0f} ms"
         + ("" if obj is not None else f", but {pkg}.{data} is not in it"))
    return obj is not None


@hook("WillowGame.WillowCustomizationManager:InitiateCustomizationRequest", Type.PRE)
def _before_request(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """Every request goes through here: the Quick Change station (through the PRI), the class select's previews
    (directly), the engine's own."""
    try:
        if not ensure_data(args.NewCustomization):
            return Block                     # its data cannot be loaded (not built yet): the request is dropped
    except Exception:  # noqa: BLE001
        _log("request: " + traceback.format_exc().splitlines()[-1])
    return None


def register(why: str = "") -> str:
    """Idempotent; needs GD_Wilhelm_SF resident."""
    if not package.ensure_loaded(why or "customs", may_load=False):
        return "package not resident"
    head, skin = defaults()
    if head is None or skin is None:
        return "definitions not resident"
    notes = []
    if ensure_customs_package(why or "customs"):
        # before the menu loads the last save: an unlock item in its backpack decodes only through the libraries
        for note in (bind_unlocks(), join_item_libraries()):
            if not note.endswith(("bound", "joined")):
                notes.append(note)
    cd = character.class_def()
    usage = unrealsdk.find_class(USAGE)
    if cd is not None and usage is not None:
        if [u for u in cd.EligibleUsage] != [usage]:
            cd.EligibleUsage = [usage]
            notes.append(f"EligibleUsage -> {USAGE}")
    try:
        cdo = usage.ClassDefaultObject
        name = str(cdo.CustomizationUsageName)
        if name in ("", "None", "Universal"):
            cdo.CustomizationUsageName = USAGE_NAME
            notes.append(f"usage name {name!r} -> {USAGE_NAME!r}")
        elif name != USAGE_NAME:
            character._log_once("usage-name", f"customs: {USAGE} is named {name!r} by another mod: left alone")
    except Exception:  # noqa: BLE001
        pass
    m = _manager()
    if m is not None:
        have = {x._path_name() for x in m.AllCustomizations if x is not None}
        added = [d.Name for d in our_definitions() if d._path_name() not in have]
        for d in our_definitions():
            if d.Name in added:
                m.AllCustomizations.append(d)
        if added:
            notes.append(f"{len(added)} listed" + (f" ({', '.join(added)})" if len(added) <= 4 else ""))
        _state["listed_len"] = len(m.AllCustomizations)      # unlocks_tick re-registers when the list changes
    for leaf in (character.SAVE_GAME, character.BOOST_SAVE_GAME):      # his new-character saves, level 1 and 30
        profile = _find("PlayerSaveGame", f"{character.PACKAGE}.{leaf}")
        if profile is not None:
            changed = _set_slots(profile, head, skin)
            if changed:
                notes.append(f"{leaf} wears " + ", ".join(changed))
    note = "; ".join(notes)
    if note:
        _log(note + (f" [{why}]" if why else ""))
    return note or "registered"


def on_save_load(save) -> None:
    """A Wilhelm save as it loads (character._fix_load_result, before the engine applies it)."""
    if not package.ensure_loaded("a Wilhelm save loading"):
        return
    register("save load")
    head, skin = defaults()
    changed = _set_slots(save, head, skin)
    if changed:
        _log("the save's customizations -> " + ", ".join(changed))
    slots = list(save.AppliedCustomizations)
    swapped = []
    for i, d in enumerate(slots):
        if d is not None and not ensure_data(d):
            fallback = skin if "Skin" in d.Name else head
            if fallback is not None:
                swapped.append(f"{d.Name} -> {fallback.Name}")
                slots[i] = fallback
    if swapped:
        save.AppliedCustomizations = tuple(slots)
        _log("the save wears customizations not built yet: his defaults for now (" + ", ".join(swapped) + ")")


def check_pawn(pawn) -> None:
    """A Wilhelm pawn PAWN_GRACE seconds in without his head / skin data: asked for through its PRI (logged, so a test
    shows whether the engine applied them itself)."""
    key = pawn._path_name()
    if key not in _state["pawns"]:
        _state["pawns"].clear()                 # only the current pawn: it grew by one per pawn (2026-10-11 audit)
    first = _state["pawns"].setdefault(key, time.monotonic())
    if first is None or time.monotonic() - first < PAWN_GRACE:
        return
    _state["pawns"][key] = None                 # once per pawn
    head, skin = defaults()
    try:
        have = {"head": pawn.HeadCustomizationData, "skin": pawn.SkinCustomizationData}
    except Exception:  # noqa: BLE001
        have = {}
    report = ", ".join(f"{k} {v._path_name() if v is not None else None}" for k, v in have.items())
    need = [d for kind, d in (("head", head), ("skin", skin))
            if d is not None and (have.get(kind) is None or not is_ours(getattr(have.get(kind), "MyDefinition", None)))]
    if not need:
        _log(f"{pawn.Name} {PAWN_GRACE:.0f} s in: the engine applied his own ({report})")
        return
    pri = pawn.PlayerReplicationInfo
    _log(f"{pawn.Name} {PAWN_GRACE:.0f} s in: {report} -> requesting {', '.join(d.Name for d in need)}")
    if pri is not None:
        for d in need:
            try:
                pri.InitiateCustomizationRequest(NewCustomization=d)
            except Exception as e:  # noqa: BLE001
                _log(f"requesting {d.Name} failed: {e}")


# ---------------------------------------------------------------- every other head and skin, and how they unlock
# GD_Wilhelm_Customs (tools/wilhelm_customs.py defs): his 126 other definitions (GD_AllCustoms_Wilhelm.Wilhelm.*), one
# unlock item + balance per droppable one (GD_Wilhelm_Items) and one item pool per BL2 reward pool
# (GD_CustomItemPools_Wilhelm.Wilhelm.<BL2 pool leaf>). customs_unlocks.json says what binds where: TPS keyed each of
# his cosmetics to the reward slot Jack's counterpart has, and the Jack mod mapped Jack's to BL2's reward pools.
CUSTOMS_FILE = "GD_Wilhelm_Customs"
UNLOCKS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "customs_unlocks.json")
SLOT_POOL = "gd_slotmachine.ItemPools.SlotMachineSkins"     # per map; five skins BL2 never drops go in (the Jack mod)
# a BL2 reward key his class id does not claim rolls the keyed pool's own contents: another character's head (the Jack
# mod, 2026-09-22). Every unclaimed key gets one of these pools of his instead, a duplicate of his own.
FALLBACK_HEAD, FALLBACK_SKIN = "Head1", "Gray"
# his sublibraries in the base game's SKU 0 asset libraries (so a save can encode an unlock item in the backpack);
# named for him, since the Jack mod's are PackageAssetSublibrary_Customs*
SUBLIBRARIES = {"ItemTypes": ("PackageAssetSublibrary_WilhelmCustoms", "ItemDefinition", "items"),
                "Balance": ("PackageAssetSublibrary_WilhelmCustomsBalance", "InventoryBalanceDefinition", "balances")}
LIBRARY_TYPES = {"ItemTypes": "ItemDefinition", "Balance": "InventoryBalanceDefinition"}
RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000     # PendingKill | Unreachable | BeginDestroyed...
TICK_SECONDS = 5.0
_unlock_state = {"table": None, "defaults_unlocked": False, "next_tick": 0.0, "customs_failed": False}


def _unlocks() -> dict:
    if _unlock_state["table"] is None:
        try:
            import json
            with open(UNLOCKS_FILE, encoding="utf-8") as fh:
                _unlock_state["table"] = json.load(fh)
        except Exception:  # noqa: BLE001
            _log("customs_unlocks.json unreadable: " + traceback.format_exc().splitlines()[-1])
            _unlock_state["table"] = {}
    return _unlock_state["table"]


def _root(obj) -> None:
    try:
        if obj is not None and not int(obj.ObjectFlags) & RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass


def _live(cls: str) -> list:
    """find_all minus class defaults and objects the engine has begun destroying (the previous map's managers linger
    until the next GC; touching them is a native crash, the Jack mod 2026-09-15)."""
    out = []
    for obj in unrealsdk.find_all(cls):
        try:
            if obj.Name.startswith("Default__") or int(obj.ObjectFlags) & RF_DEAD:
                continue
        except Exception:  # noqa: BLE001
            continue
        out.append(obj)
    return out


def reset_after_build() -> None:
    """setup.activate: his files were (re)built this launch; forget the failures recorded while they were missing."""
    _unlock_state["customs_failed"] = False
    _state["def_paths"] = None


def customs_loaded() -> bool:
    paths = list(_unlocks().get("definitions", {}).values())
    return bool(paths) and _find("CustomizationDefinition", paths[0]) is not None


def ensure_customs_package(why: str) -> bool:
    """GD_Wilhelm_Customs resident (by path, like GD_Wilhelm_SF) and its objects rooted."""
    if not customs_loaded():
        if _unlock_state["customs_failed"]:
            return False
        path = os.path.join(package.CONTENT, CUSTOMS_FILE + ".upk")
        if not os.path.exists(path):
            _unlock_state["customs_failed"] = True
            _log(f"{path} missing: only his default head and skin")
            return False
        t0 = time.perf_counter()
        try:
            unrealsdk.load_package(path)
        except Exception as e:  # noqa: BLE001
            _unlock_state["customs_failed"] = True
            _log(f"loading {CUSTOMS_FILE} failed: {e}")
            return False
        if not customs_loaded():
            _unlock_state["customs_failed"] = True
            _log(f"{CUSTOMS_FILE} loaded but its definitions are not in it: an old build?")
            return False
        _state["def_paths"] = None          # rescan: the scan before this found the defaults only
        _log(f"{CUSTOMS_FILE} loaded in {1000 * (time.perf_counter() - t0):.0f} ms ({why})")
    u = _unlocks()
    for cls, key in (("UsableCustomizationItemDefinition", "items"), ("InventoryBalanceDefinition", "balances")):
        for path in u.get(key, {}).values():
            _root(_find(cls, path))
    for e in u.get("pools", {}).values():
        _root(_find("ItemPoolDefinition", e["ours"]))
    _root(_find("AttributePresentationDefinition", u.get("presentation", "")))
    return True


def _class_id():
    return _find("PlayerClassIdentifierDefinition", f"{character.PACKAGE}.{character.CLASS_ID}")


def keyed_pools() -> list:
    """Every resident KeyedItemPoolDefinition (BL2's Rewards.* and each installed DLC's) as (path, key)."""
    out = []
    for x in _live("KeyedItemPoolDefinition"):
        try:
            out.append((x._path_name(), int(x.Key)))
        except Exception:  # noqa: BLE001
            continue
    return sorted(out, key=lambda t: t[1])


def _our_pool(leaf: str):
    for e in _unlocks().get("pools", {}).values():
        if e["ours"].rsplit(".", 1)[-1] == leaf:
            return _find("ItemPoolDefinition", e["ours"])
    return None


def _entries() -> tuple:
    """([(key, our pool)] for every unlock whose pool is resident, [missing leaves])."""
    out, missing, seen = [], [], set()
    for leaf, e in _unlocks().get("pools", {}).items():
        if (int(e["key"]), e["ours"]) in seen:        # several cosmetics share a key (a DLC's holiday pool)
            continue
        pool = _find("ItemPoolDefinition", e["ours"])
        if pool is None:
            missing.append(leaf)
            continue
        seen.add((int(e["key"]), e["ours"]))
        _root(pool)
        out.append((int(e["key"]), pool))
    return out, missing


def unlocks_bound() -> bool:
    """His reward pools on his class id. The full compare (a path per CharacterCustomizations entry: 4-6 ms, every 5 s,
    2026-10-11 audit) runs once per WillowGlobals (a new one per level) or when the class id or the array's length
    changed since it last passed."""
    cid = _class_id()
    wanted = {(int(e["key"]), e["ours"]) for e in _unlocks().get("pools", {}).values()}
    if cid is None or not wanted:
        return False
    try:
        key = (character.globals_path(), cid._path_name(), len(cid.CharacterCustomizations))
    except Exception:  # noqa: BLE001
        return False
    if _unlock_state.get("bound_key") == key:
        return True
    try:
        have = {(int(x.ItemPoolKey), x.CustomizationItemPool._path_name() if x.CustomizationItemPool is not None else None)
                for x in cid.CharacterCustomizations}
    except Exception:  # noqa: BLE001
        return False
    ok = wanted <= have
    _unlock_state["bound_key"] = key if ok else None
    return ok


def bind_unlocks() -> str:
    """His class id's CharacterCustomizations (a copy of Gaige's: her pools until this runs) -> BL2 reward key + his
    pool, plus a pool of his for every key no cosmetic of his claims. The runtime struct is (ItemPoolKey,
    CustomizationItemPool) only (the Jack mod: a TypeError on the cooked ItemPoolDefPath)."""
    cid = _class_id()
    if cid is None:
        return "unlocks: no class id yet"
    if unlocks_bound():
        return "unlocks: bound"
    entries, missing = _entries()
    if not entries:
        return "unlocks: his item pools are not resident"
    arr = cid.CharacterCustomizations
    arr.clear()
    for key, pool in entries:
        arr.emplace_struct(ItemPoolKey=key, CustomizationItemPool=pool)
    claimed = {key for key, _ in entries}
    head, skin = _our_pool(FALLBACK_HEAD), _our_pool(FALLBACK_SKIN)
    spare = []
    if head is not None and skin is not None:
        for path, key in keyed_pools():
            if key in claimed:
                continue
            claimed.add(key)
            leaf = path.rsplit(".", 1)[-1]
            arr.emplace_struct(ItemPoolKey=key, CustomizationItemPool=head if "Head" in leaf else skin)
            spare.append(f"{leaf}[{key}]")
    return (f"unlocks: {len(entries)} reward keys bound" + (f", {len(spare)} unclaimed covered ({', '.join(spare[:8])})"
                                                            if spare else "")
            + (f"; pools missing: {missing[:4]}" if missing else ""))


def _asset_path_struct(obj, package_name: str):
    """A PackageAssetSublibrary.AssetPaths entry: the path below the sublibrary's outer package, right-aligned in six
    name slots (Gaige's GD_Tulip_ClassMods sublibrary: ['None', ..., 'A_Item_Mechromancer', 'ClassMod_...'])."""
    parts = obj._path_name().split(".")
    if parts[0] == package_name:
        parts = parts[1:]
    names = ["None"] * (6 - len(parts)) + parts[-6:]
    return unrealsdk.make_struct("NameBasedObjectPath", PathComponentNames=names, IsSubobjectMask=0)


def _sublibrary(package_name: str, leaf: str, lib_type: str, objects: list):
    outer = _find("Package", package_name) or _find("Package", "Transient")
    sub = _find("PackageAssetSublibrary", f"{outer._path_name()}.{leaf}")
    if sub is None:
        from unrealsdk import construct_object
        sub = construct_object("PackageAssetSublibrary", outer, leaf)
    _root(sub)
    sub.LibraryType = unrealsdk.find_class(lib_type)
    sub.CachedPackageName = package_name
    try:
        sub.Assets = [o._path_name() for o in objects]
    except Exception:  # noqa: BLE001
        pass
    sub.AssetPaths = [_asset_path_struct(o, package_name) for o in objects]
    return sub


def _main_libraries(mgr) -> dict:
    """type leaf -> the base game's PackageAssetLibrary in this manager's SKU 0 set."""
    out = {}
    for st in mgr.RuntimeAssetLibraries:
        if int(st.Id) != 0:
            continue
        for lib in st.Libraries:
            try:
                lt = lib.LibraryType.Name if lib is not None and lib.LibraryType is not None else ""
            except Exception:  # noqa: BLE001
                continue
            for leaf, cls_name in LIBRARY_TYPES.items():
                if lt == cls_name:
                    out[leaf] = lib
        break
    return out


def libraries_joined() -> bool:
    """His sublibraries at their fixed indices (sublibs.py): one entry read per library. Every 5 s this used to scan
    every AssetLibraryManager (find_all) and turn whole Sublibraries arrays into strings: a 17-29 ms hitch every
    5 s (the CV mod's frame profiler, 2026-10-08)."""
    from . import sublibs
    pkg = _items_package()
    for leaf, (sub_leaf, _cls, _key) in SUBLIBRARIES.items():
        try:
            main = sublibs._find("PackageAssetLibrary", sublibs.LIBRARIES[leaf][1])
            index = sublibs.index_of("Wilhelm", leaf, 0)
            if main is None or len(main.Sublibraries) <= index:
                return False
            if str(main.Sublibraries[index]).lower() != f"{pkg}.{sub_leaf}".lower():
                return False
        except Exception:  # noqa: BLE001
            return False
    return True


def _items_package() -> str:
    items = list(_unlocks().get("items", {}).values())
    return items[0].split(".")[0] if items else "GD_Wilhelm_Items"


def join_item_libraries() -> str:
    """His items and balances appended to the base game's SKU 0 libraries in every live manager (a new manager per
    map; the library objects are cooked and keep the append). No DLC item set on the balances: that route makes the
    item DLC content behind a native licence check (the Jack mod, 2026-09-15)."""
    if libraries_joined():
        return "libraries: joined"
    u = _unlocks()
    pkg = _items_package()
    subs = {}
    for leaf, (sub_leaf, cls, key) in SUBLIBRARIES.items():
        objs = [o for o in (_find("UsableCustomizationItemDefinition" if key == "items" else "InventoryBalanceDefinition",
                                  p) for p in u.get(key, {}).values()) if o is not None]
        if not objs:
            return f"libraries: his {key} are not resident"
        subs[leaf] = _sublibrary(pkg, sub_leaf, cls, objs)
    # a fixed block per mod (sublibs.py, shared by all our mods, never edited here): appended in load order, a saved
    # item's sublibrary index moved with the installed mod set (2026-10-08). Wilhelm: ItemTypes 123, Balance 161.
    from . import sublibs
    return "libraries: " + ", ".join(sublibs.claim_all("Wilhelm", [(leaf, 0, sub) for leaf, sub in subs.items()]))


def slot_machine_patched() -> bool:
    pool = _find("ItemPoolDefinition", SLOT_POOL)
    if pool is None:
        return True
    try:
        have = {x.ItmPoolDefinition._path_name() for x in pool.BalancedItems if x.ItmPoolDefinition is not None}
    except Exception:  # noqa: BLE001
        return False
    return all(p in have for p in _unlocks().get("slot_machine", []))


def patch_slot_machine() -> str:
    """The five skins BL2 never drops (their keys only the promo packs use) in this map's slot-machine skin pool, next
    to BL2's Tediore / Vladof Uncommon entries. BL2's BalancedInventoryData has no ProbabilityDisplayString (TPS's): the
    Jack mod's TypeError, 2026-09-25."""
    pool = _find("ItemPoolDefinition", SLOT_POOL)
    if pool is None:
        return "slot machines: none in this map"
    if slot_machine_patched():
        return "slot machines: patched"
    have = {x.ItmPoolDefinition._path_name() for x in pool.BalancedItems if x.ItmPoolDefinition is not None}
    n = 0
    for path in _unlocks().get("slot_machine", []):
        ours = _find("ItemPoolDefinition", path)
        if ours is None or path in have:
            continue
        try:
            prob = unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=1.0, BaseValueScaleConstant=1.0)
            pool.BalancedItems.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, Probability=prob,
                                              bDropOnDeath=True)
        except Exception:  # noqa: BLE001
            pool.BalancedItems.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, bDropOnDeath=True)
            last = pool.BalancedItems[len(pool.BalancedItems) - 1]
            last.Probability.BaseValueConstant = 1.0
            last.Probability.BaseValueScaleConstant = 1.0
        have.add(path)
        n += 1
    return f"slot machines: {n} of his skins added"


def ensure_defaults_unlocked(pc) -> None:
    """His default head and skin, and what TPS shipped unlocked (the F/G/H colours, Gearbox, Beany Badass, Star Hawk:
    customs_unlocks.json default_unlocked), unlocked for this profile once per session (BL2 does not treat a runtime
    definition as unlocked by itself, the Jack mod 2026-09-16)."""
    if _unlock_state["defaults_unlocked"] or pc is None:
        return
    m = _manager()
    if m is None:
        return
    paths = [HEAD_DEF, SKIN_DEF] + [_unlocks().get("definitions", {}).get(leaf, "")
                                    for leaf in _unlocks().get("default_unlocked", [])]
    n = 0
    for path in paths:
        d = _find("CustomizationDefinition", path)
        if d is None:
            return                      # the customs package is not resident yet: next tick
        try:
            r = m.IsCustomizationUnlocked(Definition=d, Controller=pc, IsNew=0)
            if isinstance(r, tuple):    # (ReturnValue, IsNew): the out param rides along
                r = r[0]
            if not r:
                m.SetCustomizationLocked(Definition=d, Controller=pc, bLocked=False)
                n += 1
        except Exception:  # noqa: BLE001
            _log(f"unlocking {d.Name} failed: " + traceback.format_exc().splitlines()[-1])
            return
    _unlock_state["defaults_unlocked"] = True
    if n:
        try:
            pc.WriteCustomizationUnlocksToProfile()
        except Exception:  # noqa: BLE001
            pass
        _log(f"defaults unlocked ({n} of {len(paths)} were locked)")


def unlocks_tick(pc) -> None:
    """Every TICK_SECONDS from PlayerTick (any character: the class id and the libraries are session-wide; the slot
    machines only for his sessions): re-binds whatever a map change or a re-registration reset."""
    now = time.monotonic()
    if now < _unlock_state["next_tick"] or not customs_loaded():
        return
    _unlock_state["next_tick"] = now + TICK_SECONDS
    m = _manager()
    try:
        if m is not None and len(m.AllCustomizations) != _state.get("listed_len"):
            register("the customization list changed")
    except Exception:  # noqa: BLE001
        pass
    notes, times = [], []

    def timed(label, fn):
        t0 = time.perf_counter()
        r = fn()
        times.append((label, (time.perf_counter() - t0) * 1000.0))
        return r

    if _class_id() is not None and not timed("bound", unlocks_bound):      # none until the roster registers him
        notes.append(timed("bind", bind_unlocks))
    if not timed("joined", libraries_joined):
        notes.append(timed("join", join_item_libraries))
    if character.is_wilhelm(pc) and not timed("slots", slot_machine_patched):
        notes.append(timed("patch", patch_slot_machine))
    timed("defaults", lambda: ensure_defaults_unlocked(pc))
    timed("unlockall", lambda: ensure_unlock_all(pc))
    if notes:
        _log("; ".join(notes))
    total = sum(ms for _, ms in times)
    if total > 4.0 and now >= _unlock_state.get("cost_logged", 0.0):
        _unlock_state["cost_logged"] = now + 60.0
        character.diag("unlocks cost " + ", ".join(f"{k} {ms:.1f} ms" for k, ms in times) + f" (total {total:.1f} ms)")


# --- the "Unlock all cosmetics" mod setting (the Jack mod's, 2026-09-17) ---------------------------------------------
# On: every head and skin of his unlocked for the profile, re-applied once per session. Off: nothing is re-locked
# (earned and unlocked look the same); `enforcer lockall` puts a profile back to the starting set on request.
_unlock_all = {"option": None, "applied": False}


def _on_change_kwarg(callback) -> dict:
    """mods_base renamed on_change to on_change_anytime; players run both (the Jack mod's diag.on_change)."""
    try:
        import inspect
        from mods_base import BoolOption
        name = "on_change_anytime" if "on_change_anytime" in inspect.signature(BoolOption).parameters else "on_change"
    except Exception:  # noqa: BLE001
        name = "on_change_anytime"
    return {name: callback}


def make_option():
    from mods_base import BoolOption

    def changed(_option, value) -> None:
        _unlock_all["applied"] = False
        if not value:
            _log("unlock all cosmetics: off (what is unlocked stays; `enforcer lockall` resets a profile)")
            return
        try:
            from mods_base import get_pc
            pc = get_pc()
            if pc is not None and _manager() is not None and customs_loaded():
                _log("unlock all cosmetics: " + unlock_all(pc))
                _unlock_all["applied"] = True
        except Exception:  # noqa: BLE001
            _log("unlock all cosmetics failed: " + traceback.format_exc().splitlines()[-1])

    _unlock_all["option"] = BoolOption("Unlock all cosmetics", False, "On", "Off",
                                       description="All of Wilhelm's heads and skins without finding them. Off keeps "
                                                   "what you have.", **_on_change_kwarg(changed))
    return _unlock_all["option"]


def ensure_unlock_all(pc) -> None:
    opt = _unlock_all["option"]
    if _unlock_all["applied"] or opt is None or not opt.value or pc is None or not customs_loaded():
        return
    _unlock_all["applied"] = True
    _log("unlock all cosmetics (setting on): " + unlock_all(pc))


def _set_all_locked(pc, locked: bool, keep=()) -> str:
    m = _manager()
    if m is None:
        return "no customization manager"
    n = 0
    for leaf, path in _unlocks().get("definitions", {}).items():
        d = _find("CustomizationDefinition", path)
        if d is None or leaf in keep:
            continue
        try:
            m.SetCustomizationLocked(Definition=d, Controller=pc, bLocked=locked)
            n += 1
        except Exception:  # noqa: BLE001
            return f"failed at {leaf}: " + traceback.format_exc().splitlines()[-1]
    try:
        pc.WriteCustomizationUnlocksToProfile()
    except Exception:  # noqa: BLE001
        pass
    return f"{n} {'locked' if locked else 'unlocked'}" + (f" ({len(keep)} starting ones kept)" if keep else "")


def unlock_all(pc) -> str:
    return _set_all_locked(pc, False)


def lock_all(pc) -> str:
    """Back to the starting set (his defaults are not in the table and stay unlocked)."""
    _unlock_state["defaults_unlocked"] = False
    return _set_all_locked(pc, True, keep=set(_unlocks().get("default_unlocked", [])))


def unlocks_status() -> str:
    u, cid = _unlocks(), _class_id()
    entries, missing = _entries()
    return (f"table: {len(u.get('pools', {}))} keyed, {len(u.get('slot_machine', []))} slot-machine, "
            f"{len(u.get('default_unlocked', []))} default-unlocked; customs package {customs_loaded()}; class id entries "
            f"{len(cid.CharacterCustomizations) if cid is not None else 'no class id'}, bound {unlocks_bound()}; pools "
            f"resident {len(entries)}, missing {missing[:4]}; libraries {libraries_joined()}; slot machine "
            f"{'none here' if _find('ItemPoolDefinition', SLOT_POOL) is None else slot_machine_patched()}; defaults "
            f"unlocked {_unlock_state['defaults_unlocked']}")


def give(pc, leaf: str, level: int = 1) -> str:
    """The unlock item of one of his cosmetics dropped in front of you (`enforcer give Skin_BlueA`); `pool:<leaf>` rolls a
    BL2 reward pool through his class id's keys, the way a boss does (`enforcer give pool:Head2`)."""
    kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
    if leaf.startswith("pool:"):
        name = leaf[5:]
        pool = next((_find("KeyedItemPoolDefinition", p) for p, _k in keyed_pools()
                     if p.rsplit(".", 1)[-1].lower() == name.lower()), None)
        if pool is None:
            return f"no reward pool {name} resident"
        ret = kernel.SpawnBalancedInventoryFromPool(Definition=pool, GameStage=level, AwesomeLevel=0, ContextSource=pc.Pawn,
                                                    SpawnedInventory=[], OuterPoolChance=1.0,
                                                    GameStageVarianceFormula=None, bInventoryMayDropOnDeath=True)
    else:
        path = _unlocks().get("balances", {}).get(leaf)
        bal = _find("InventoryBalanceDefinition", path) if path else None
        if bal is None:
            return f"{leaf}: no unlock item ({'unlocked from the start' if leaf in _unlocks().get('default_unlocked', []) else 'not resident or not his'})"
        ret = kernel.SpawnBalancedInventoryFromInventoryBalanceDefinition(InvBalanceDefinition=bal, Quantity=1,
                                                                          GameStage=level, AwesomeLevel=0,
                                                                          ContextSource=pc.Pawn, SpawnedInventory=[])
    ok, spawned = ret if isinstance(ret, tuple) else (ret, [])
    import math
    pawn = pc.Pawn
    yaw = float(pawn.Rotation.Yaw) * math.pi / 32768.0
    names = []
    for k, inv in enumerate(spawned or []):
        loc = unrealsdk.make_struct("Vector", X=pawn.Location.X + math.cos(yaw) * 150 + k * 30,
                                    Y=pawn.Location.Y + math.sin(yaw) * 150, Z=pawn.Location.Z + 40)
        vel = unrealsdk.make_struct("Vector", X=math.cos(yaw) * 60, Y=math.sin(yaw) * 60, Z=120)
        inv.DropFrom(StartLocation=loc, StartVelocity=vel, bTorque=False,
                     Torque=unrealsdk.make_struct("Vector", X=0, Y=0, Z=0), bForceNoRBPhysics=False)
        try:
            names.append(inv.DefinitionData.ItemDefinition.Name)
        except Exception:  # noqa: BLE001
            names.append(inv.Name)
    return f"{leaf}: {ok} -> {names}"


HOOKS = [_before_request]
