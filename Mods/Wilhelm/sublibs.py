"""Fixed save indices for our mods' asset sublibraries. Every mod of ours ships this same file (keep the copies
identical; bump REGISTRY_VERSION when the table changes).

A save stores each asset as (library type, sublibrary index, asset index). Mods used to append their
sublibraries to the game's main libraries in whatever order they happened to run, so the index of a mod's
sublibrary moved with what else was installed (all-profile log, 2026-10-08: Lawbringer's customs between the
Doppelganger's customs and its class mods), and a save made with one set of mods decoded wrongly with another.

Here every mod owns a fixed block per library, after the game's cooked sublibraries. claim() puts a
sublibrary at its exact index: shorter lists are padded with empty placeholder sublibraries (rooted, under
Transient), a placeholder already sitting on the index is replaced, and anything else there is reported, never
moved. So neither load order nor which mods are installed changes an index.

Limits (AssetLibraryManager.LibraryConfigs, measured 2026-10-08 with `tpsgear libs`): sublibrary bits
WeaponTypes 7 (128), WeaponParts 6 (64), ItemTypes 9 (512), ItemParts 6 (64), Manufacturer 4 (16), Balance 10 (1024).
WeaponParts is the tight one: plan new weapon packages against its blocks.
"""
import traceback

import unrealsdk

REGISTRY_VERSION = 2
RF_ROOTSET = 0x4000
PLACEHOLDER_PREFIX = "OurModsReserved_"

# library -> (the class its sublibraries declare, the game's cooked main library, cooked sublibrary count)
LIBRARIES = {
    "WeaponTypes": ("WeaponTypeDefinition", "GD_AssetLibraries.Inventory.AL_WeaponTypes", 39),
    "WeaponParts": ("WeaponPartDefinition", "GD_AssetLibraries.Inventory.AL_WeaponParts", 14),
    "ItemTypes": ("ItemDefinition", "GD_AssetLibraries.Inventory.AL_ItemTypes", 103),
    "ItemParts": ("ItemPartDefinition", "GD_AssetLibraries.Inventory.AL_ItemParts", 6),
    "Manufacturer": ("ManufacturerDefinition", "GD_AssetLibraries.Inventory.AL_Manufacturer", 2),
    "Balance": ("InventoryBalanceDefinition", "GD_AssetLibraries.Inventory.AL_Balance", 141),
}

# mod -> library -> (first index, block size). The Doppelganger (released) keeps the indices it has always had
# on its own: ItemTypes 103 customs + 104 class mods, ItemParts 6, Balance 141 customs + 142 class mods.
# Never move or shrink a block once a release uses it; new mods and growth go in the free space at the end.
# v2 (2026-10-08): Borderlandia WeaponParts 56-57 (its Magma Storm parts sat on TPS gear's #14).
BLOCKS = {
    "Doppelganger":     {"ItemTypes": (103, 8), "ItemParts": (6, 2), "Balance": (141, 8)},
    "ExtraSkillTrees":  {"ItemTypes": (111, 4), "ItemParts": (8, 2), "Balance": (149, 4)},
    "Zane":             {"ItemTypes": (115, 8), "ItemParts": (10, 2), "Balance": (153, 8)},
    "Wilhelm":          {"ItemTypes": (123, 8), "ItemParts": (12, 2), "Balance": (161, 8)},
    "Aurelia":          {"ItemTypes": (131, 8), "ItemParts": (14, 2), "Balance": (169, 8)},
    "Lawbringer":       {"ItemTypes": (139, 8), "ItemParts": (16, 2), "Balance": (177, 8)},
    "Borderlandia":     {"WeaponParts": (56, 2), "ItemTypes": (147, 16), "ItemParts": (18, 4), "Balance": (185, 32)},
    "TPSGear":          {"WeaponTypes": (39, 4), "WeaponParts": (14, 16), "ItemTypes": (163, 16),
                         "ItemParts": (22, 8), "Manufacturer": (2, 2), "Balance": (217, 32)},
    "Lasers":           {"WeaponTypes": (43, 4), "WeaponParts": (30, 8), "ItemTypes": (179, 8),
                         "ItemParts": (30, 2), "Manufacturer": (4, 1), "Balance": (249, 16)},
    "Cryo":             {"WeaponTypes": (47, 2), "WeaponParts": (38, 6), "ItemTypes": (187, 8),
                         "ItemParts": (32, 2), "Balance": (265, 8)},
    "ClaptasticVoyage": {"WeaponTypes": (49, 6), "WeaponParts": (44, 12), "ItemTypes": (195, 16),
                         "ItemParts": (34, 6), "Manufacturer": (5, 2), "Balance": (273, 32)},
}


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:  # noqa: BLE001  not loaded is a normal answer
        return None


def index_of(mod: str, lib: str, ordinal: int) -> int:
    """The fixed index of the mod's `ordinal`-th sublibrary of that library (0-based)."""
    start, size = BLOCKS[mod][lib]
    if not 0 <= ordinal < size:
        raise ValueError(f"{mod} {lib}: sublibrary #{ordinal} is past its block of {size} (sublibs.py BLOCKS)")
    return start + ordinal


def _placeholder(lib: str, index: int):
    name = f"{PLACEHOLDER_PREFIX}{lib}_{index}"
    sub = _find("PackageAssetSublibrary", "Transient." + name)
    if sub is None:
        transient = unrealsdk.find_object("Package", "Transient")
        sub = unrealsdk.construct_object("PackageAssetSublibrary", transient, name, RF_ROOTSET)
        sub.LibraryType = unrealsdk.find_class(LIBRARIES[lib][0])
    if not int(sub.ObjectFlags) & RF_ROOTSET:
        sub.ObjectFlags = int(sub.ObjectFlags) | RF_ROOTSET
    return sub


def is_placeholder(path: str) -> bool:
    return path.split(".")[-1].startswith(PLACEHOLDER_PREFIX)


def claim(lib: str, index: int, sub) -> str:
    """Put `sub` at `index` of the game's main library `lib` (Sublibraries path + SublibraryLinks). Returns a
    short note: 'ok' when it already sat there; 'claimed' / 'replaced placeholder'; or the conflict."""
    main = _find("PackageAssetLibrary", LIBRARIES[lib][1])
    if main is None:
        return f"{LIBRARIES[lib][1]} not resident"
    # case-insensitive, as FNames are: a path can come back in another package's casing (TPS gear, 2026-10-08)
    path = sub._path_name()
    names = [str(x) for x in main.Sublibraries]
    lower = [n.lower() for n in names]
    links = main.SublibraryLinks
    if len(links) != len(names):
        return f"{lib}: {len(names)} sublibraries but {len(links)} links: not touching it"
    if path.lower() in lower and lower.index(path.lower()) != index:
        return f"{lib}: {path} already at #{lower.index(path.lower())}, wanted #{index}: left there (restart the game)"
    while len(names) < index:
        pad = _placeholder(lib, len(names))
        main.Sublibraries.append(pad._path_name())
        links.append(pad)
        names.append(pad._path_name())
    if len(names) == index:
        main.Sublibraries.append(path)
        links.append(sub)
        return "claimed"
    here = names[index]
    if here.lower() == path.lower():
        if links[index] is None or links[index]._path_name().lower() != path.lower():
            links[index] = sub
        return "ok"
    if is_placeholder(here):
        main.Sublibraries[index] = path
        links[index] = sub
        return "replaced placeholder"
    return f"{lib}: #{index} is held by {here}: CONFLICT, not registered (a mod without sublibs.py appended there?)"


def claim_all(mod: str, subs: list) -> list:
    """[(lib, ordinal, sublibrary)] -> one note per entry, '<lib>#<index> <note>'; never raises."""
    notes = []
    for lib, ordinal, sub in subs:
        try:
            index = index_of(mod, lib, ordinal)
            notes.append(f"{lib}#{index} {claim(lib, index, sub)}")
        except Exception:  # noqa: BLE001
            notes.append(f"{lib}#{ordinal}: " + traceback.format_exc().splitlines()[-1][:140])
    return notes


def check_cooked() -> list:
    """Cooked counts as expected? A different count (another game version) would shift every block."""
    out = []
    for lib, (_cls, path, cooked) in LIBRARIES.items():
        main = _find("PackageAssetLibrary", path)
        if main is None:
            continue
        names = [str(x) for x in main.Sublibraries]
        theirs = [i for i, n in enumerate(names) if i < cooked and not is_placeholder(n)]
        if len(names) < cooked or len(theirs) != cooked:
            out.append(f"{lib}: expected {cooked} cooked sublibraries, found {len(theirs)}")
    return out
