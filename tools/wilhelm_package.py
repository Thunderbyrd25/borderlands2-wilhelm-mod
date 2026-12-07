"""
GD_Wilhelm_SF.upk: Wilhelm's playable package, loaded by path from DLC/Wilhelm/Compat/Content at startup and kept
resident (the Zane mod's route: tools/zane_package.py there).

    python tools/wilhelm_package.py [--install]

Input: work/gate/GD_WilhelmGate_SF.upk (tools/wilhelm_gate.py: Gaige's streaming package with his pawn, body
class, meshes, materials, animations, anim trees and default head copied in; gate 1 passed 2026-10-03). On top:

1. His own on-demand marker. The gate pointed the pawn's LinkedOnDemandPackage at Gaige's marker; here TPS's
   GD_Enforcer_Streaming.Marker.EnforcerMarker is copied in and used. The mod registers "GD_Enforcer_Streaming" in
   WillowPlayerPawnDataManager.LoadedOnDemandPackageNames, which lets the native async pawn loader take his class's
   PawnArchetypePath (GD_Enforcer_Streaming.Pawn_Enforcer) without looking for a file by name (the Jack mod's
   characterslot.py, same mechanism for its own path).
2. His default head and skin as real customizations, the way Gaige's package carries hers: her streaming package
   already holds her definitions as forced exports (GD_DefaultCustoms_Tulip.Mechro.Head/Skin_Default); the data
   objects come from her CD_Mechro_Head/Skin_Default_SF. Renamed to his (CD_Wilhelm_Head/Skin_Default.Default,
   GD_DefaultCustoms_Wilhelm.Wilhelm.Head/Skin_Default) and re-tagged: HeadMesh = his head, BodyMaterial /
   HeadMaterial = his instances, usage CustomizationUsage_ExtraPlayerE (the character mod ID registry: Jack C, Zane D,
   Wilhelm E), profile entry 300 (always unlocked, as TPS has them), no DLC set (a DLC set is a licence gate),
   TPS's names ("Wilhelm", "Wilhelm's Battle Gear").
3. Nothing inherited keeps its path. This package loads at startup, before any character's, so every copy in it
   would win its path for the whole session: an AkEvent copy loses its bank (silent sounds for everyone), a copy of a
   texture streamed from a DLC cache draws black (the Jack mod's lessons). Every top-level namespace becomes
   WilhelmCopy_<name>, except his own and the shared engine ones his materials use (Common_Materials, the flesh
   physical material; the Zane package's rule). His content keeps working: references are by index and follow.
"""
import argparse
import json
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
UPK = os.path.join(HERE, "upktools")
sys.path.insert(0, HERE)
sys.path.insert(0, UPK)
import wilhelm_inventory as wi                      # noqa: E402
import upk_copy_exports                             # noqa: E402
from upk_dump_props import Pkg                      # noqa: E402

WORK = os.path.join(REPO, "work", "package")
GATE = os.path.join(REPO, "work", "gate", "GD_WilhelmGate_SF.upk")
TPS_STREAMING = os.path.join(REPO, "work", "tps", "GD_Enforcer_Streaming_SF.upk")
OUT_NAME = "GD_Wilhelm_SF.upk"
BL2 = wi.BL2_DEFAULT
TULIP = os.path.join(BL2, "DLC", "Tulip", "Compat", "Content")

USAGE = "CustomizationUsage_ExtraPlayerE"
PAWN = "GD_Enforcer_Streaming.Pawn_Enforcer"
MARKER = "GD_Enforcer_Streaming.Marker.EnforcerMarker"
HEAD_MASK = "Char_Co_Enforcer.Textures.WilhelmHead_MASK"
# his base textures, which the skin packages import from here (tools/wilhelm_customs.py)
BASE_TEXTURES = ("WilhelmBody_DIFF", "WilhelmBody_NORM", "WilhelmBody_MASK", "WilhelmHead_DIFF", "WilhelmHead_NORM",
                 "WilhelmHead_MASK")
# his own namespaces (from TPS), and the shared ones his materials need at their real paths
OWN_NAMESPACES = {"GD_Enforcer_Streaming", "Char_Co_Enforcer", "Anim_Co_Enforcer", "Anim_Co_1st_Person",
                  "Anim_Co_VengeanceCannon", "Anim_EnforcerSoldier", "CD_Heads_Enforcer_MainGame",
                  "cd_skins_enforcer_maingame",
                  # gate 2, Wolf: TPS-only names BL2 has nothing under (checked with upk_grep_names, 2026-10-03)
                  "GD_Cork_PersonalAssistant", "GD_Balance_SkillActors", "Weap_Co_WilhelmDrone", "Anim_Co_WilhelmDrone",
                  "GD_ProbeShared", "GD_Enforcer_Skills"}
KEEP = {"Common_Materials", "GD_PhysicalMaterial_Flesh"}
RENAMED = {"CD_Mechro_Head_Default": "CD_Wilhelm_Head_Default", "CD_Mechro_Skin_Default": "CD_Wilhelm_Skin_Default",
           "GD_DefaultCustoms_Tulip": "GD_DefaultCustoms_Wilhelm",
           # the package export a cooked file carries under its own name (TPS's files have theirs): left at Gaige's,
           # it would put a package of her file's name in memory before her file loads
           "GD_Tulip_Mechro_Streaming_SF": "GD_Wilhelm_SF",
           # his class mods (tools/wilhelm_gate.py COM_STARTUP, 2026-10-10): TPS's namespaces for them under names of his
           # own: other mods port TPS content too (CV_TPSBase_SF ships TPS paths), and a same-named copy loaded first
           # would win the path. Mods/Enforcer/classmods.py finds everything by these paths
           "GD_Cork_ClassMods_SMJ": "GD_Wilhelm_ClassMods", "GD_Cork_ItemGrades": "GD_Wilhelm_ItemGrades",
           "GD_Cork_Itempools": "GD_Wilhelm_Itempools", "Item_Co_ClassMods": "Item_Wilhelm_ClassMods"}
# class-mod objects renamed for what they are in BL2 (the user's spec, 2026-10-10; the Jack mod's v72 renames): TPS's
# Eridian Vanquisher is BL2's Slayer Of Terramorphous and the Celestial Enforcer the Legendary Enforcer. Paths after
# step 3; the leaf is the new name (their children follow, references are by index)
_CM = "GD_Wilhelm_ClassMods."
_CB = "GD_Wilhelm_ItemGrades.ClassMods.BalDef_ClassMod_Enforcer_06_"
OBJECT_RENAMES = (
    (_CM + "A_Item_Enforcer.ClassMod_Enforcer_Z_EridianVanquisher", "ClassModDefinition", "ClassMod_Enforcer_Z_SlayerOfTerramorphous"),
    (_CM + "A_Item_Enforcer.ClassMod_Enforcer_Z_CelestialEnforcer", "ClassModDefinition", "ClassMod_Enforcer_Z_LegendaryEnforcer"),
    (_CM + "Prefix_Enforcer.Prefix_CelestialEnforcer", "ItemNamePartDefinition", "Prefix_LegendaryEnforcer"),
    (_CB + "EridianVanquisher", "ClassModBalanceDefinition", "BalDef_ClassMod_Enforcer_06_SlayerOfTerramorphous"),
    ("GD_Wilhelm_Itempools.ClassModPools.Pool_ClassMod_Enforcer_06_EridianVanquisher", "ItemPoolDefinition",
     "Pool_ClassMod_Enforcer_06_SlayerOfTerramorphous"),
)
# Objects of his own namespaces that another of our mods now owns at the same path (all our mods load together, and
# two packages exporting one path replace each other's objects at load). TPS cooked its first-person laser AnimSet
# into his streaming package, so the gate's Anim_Co_1st_Person copy carries it (69 exports); the lasers mod owns that
# path (user, 2026-11-17: "lasers should own all the laser stuff"). Nothing of his references it (upk_find_refs,
# 2026-11-21: only the set's own sequences; his hands use 1st_Person_Enforcer_Skills / _VengeanceCannon), so ours
# keeps working under a name of his own: (path after step 3, class, new leaf; children follow, references are by index)
SHARED_RENAMES = (
    ("Anim_Co_1st_Person.1st_Person_Laser", "AnimSet", "1st_Person_Laser_Wilhelm"),
)
# paths (lower case, with everything under them) his package must never export: the lasers mod's
LASERS_OWNED = ("anim_co_1st_person.1st_person_laser", "anim_co_1st_person.laser")
COPY_PREFIX = "WilhelmCopy_"
# his player dialog group and Wolf's / Saint's (paths after step 3), parent group cleared in step 4d
DIALOG_GROUPS = (COPY_PREFIX + "GD_Cork_Dialog_Player.VOBD_Player_Enforcer.DialogGroup_PL_Enforcer",
                 COPY_PREFIX + "GD_Cork_Dialog_Friend_PA.Groups.DialogGroups_VOBD_PersonalAssistant")
DEFS ="GD_DefaultCustoms_Wilhelm.Wilhelm"
BODY_CLASS = "GD_Enforcer_Streaming.BodyClass_Enforcer"
DEFAULTS = (  # kind, Gaige's package, her data path, our data path, definition leaf, display name, the data's tags
    ("head", "CD_Mechro_Head_Default_SF", "CD_Mechro_Head_Default.Default", "CD_Wilhelm_Head_Default.Default",
     "Head_Default", "Wilhelm", {"HeadMesh": "CD_Heads_Enforcer_MainGame.Skel_Enf000|SkeletalMesh"}),
    ("skin", "CD_Mechro_Skin_Default_SF", "CD_Mechro_Skin_Default.Default", "CD_Wilhelm_Skin_Default.Default",
     "Skin_Default", "Wilhelm's Battle Gear",
     {"BodyMaterial": "Char_Co_Enforcer.Material.Mati_Enforcer_Body|MaterialInstanceConstant",
      "HeadMaterial": "Char_Co_Enforcer.Material.Mati_Enforcer_Head|MaterialInstanceConstant"}),
)


def log(msg):
    print(msg, flush=True)
    with open(os.path.join(WORK, "build.log"), "a", encoding="utf-8") as fh:
        fh.write(msg + "\n")


class Chain:
    """Tool runs alternating between two work files (the Jack mod's build_customs.Build)."""

    def __init__(self, start):
        self.a, self.b = os.path.join(WORK, "a.upk"), os.path.join(WORK, "b.upk")
        self.cur = start
        self.tool("upk_relayout")

    def out(self):
        return self.b if self.cur == self.a else self.a

    def tool(self, name, *args, src_first=False):
        """Run a forked package tool on the current file. Most take (in, out, ...); the copy-style ones take
        (ours, source, out, ...): pass src_first=True with the source as the first arg."""
        out = self.out()
        argv = [self.cur, args[0], out, *args[1:]] if src_first else [self.cur, out, *args]
        r = subprocess.run([sys.executable, os.path.join(UPK, name + ".py"), *map(str, argv)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        with open(os.path.join(WORK, "build.log"), "a", encoding="utf-8") as fh:
            fh.write(f"$ {name} {' '.join(map(str, args))}\n{r.stdout}{r.stderr}\n")
        if r.returncode != 0:
            raise SystemExit(f"{name} failed:\n{(r.stdout + r.stderr)[-3000:]}")
        self.cur = out
        return r.stdout

    def copy(self, source, paths):
        """Exports (and their outer chain) from another package; the copier needs the tables at EOF and leaves
        its data after them, so a relayout follows."""
        c = upk_copy_exports.Copier(self.cur, source)
        data = c.copy(paths, children=False)
        out = self.out()
        with open(out, "wb") as fh:
            fh.write(data)
        self.cur = out
        with open(os.path.join(WORK, "build.log"), "a", encoding="utf-8") as fh:
            fh.write(f"$ copy {os.path.basename(source)} {paths}\n" + "".join(f"  note {n}\n" for n in c.notes))
        self.tool("upk_relayout")
        return c


def build() -> str:
    os.makedirs(WORK, exist_ok=True)
    if os.path.exists(os.path.join(WORK, "build.log")):
        os.remove(os.path.join(WORK, "build.log"))
    if not os.path.exists(GATE):
        raise SystemExit(f"{GATE} missing: python tools/wilhelm_gate.py")
    c = Chain(GATE)

    log("1. his on-demand marker")
    c.copy(TPS_STREAMING, ["GD_Enforcer_Streaming.Marker", MARKER])
    c.tool("upk_set_tag", PAWN, "LinkedOnDemandPackage", MARKER + "|WillowOnDemandPackageMarker")

    log("1b. his head mask (the skins' head instances use it; his default head has none), inlined from TPS")
    tps_skin = wi.inflate(os.path.join(wi.TPS_DEFAULT, "WillowGame", "CookedPCConsole", "CD_Enforcer_Skin_BanditA_SF.upk"),
                          os.path.join(REPO, "work", "tps", "cd", "CD_Enforcer_Skin_BanditA_SF.upk"))
    c.copy(tps_skin, [HEAD_MASK])
    c.tool("upk_reinline_from_tps", tps_skin, os.path.join(wi.TPS_DEFAULT, "WillowGame", "CookedPCConsole"),
           f"{HEAD_MASK}={HEAD_MASK}")
    c.tool("upk_relayout")

    log("2. the default head and skin data objects from Gaige's CD packages")
    for kind, pkg, data, ours, leaf, display, tags in DEFAULTS:
        src = wi.inflate(os.path.join(TULIP, pkg + ".upk"), os.path.join(REPO, "work", "bl2", pkg + ".upk"))
        c.copy(src, [data])

    log("3. every inherited namespace moved under WilhelmCopy_")
    pkg = Pkg(c.cur)
    tops = sorted({pkg.full_path(j + 1) for j in range(len(pkg.exports))
                   if pkg.exports[j][2] == 0 and pkg.class_of(j + 1).split(".")[-1] == "Package"})
    renames = {}
    for top in tops:
        if top in OWN_NAMESPACES or top in KEEP:
            continue
        renames[top] = RENAMED.get(top, COPY_PREFIX + top)
    c.tool("upk_add_names", *sorted(set(renames.values()) | {"Wilhelm", USAGE}
                                    | {leaf for _p, _c, leaf in OBJECT_RENAMES + SHARED_RENAMES}))
    c.tool("upk_add_import", f"WillowGame.{USAGE}|Core|Class")
    c.tool("upk_relayout")
    # imports of BL2 objects hang under these EXPORT package stubs; renamed with them they pointed at WilhelmCopy_*
    # paths nothing has (283 None references: Wolf's damage 0, his health 0 / 0; 2026-10-04): detach them first
    c.tool("upk_detach_imports", ",".join(sorted(renames)))
    c.tool("upk_relayout")
    specs = [f"{old}|Package|-|{new}" for old, new in renames.items()]
    specs.append("GD_DefaultCustoms_Tulip.Mechro|Package|-|Wilhelm")
    c.tool("upk_rename_export", *specs)
    c.tool("upk_rename_export", *(f"{path}|{cls}|-|{leaf}" for path, cls, leaf in OBJECT_RENAMES))
    log("  class mods: " + ", ".join(f"{path.split('.')[-1]} -> {leaf}" for path, _c, leaf in OBJECT_RENAMES))
    c.tool("upk_rename_export", *(f"{path}|{cls}|-|{leaf}" for path, cls, leaf in SHARED_RENAMES))
    log("  owned by another of our mods, renamed: " + ", ".join(f"{path} -> {leaf}" for path, _c, leaf in SHARED_RENAMES))
    log(f"  {len(renames)} namespaces renamed: " + ", ".join(f"{a}->{b}" for a, b in renames.items() if not b.startswith(COPY_PREFIX))
        + f"; {sum(b.startswith(COPY_PREFIX) for b in renames.values())} under {COPY_PREFIX}")

    log("4. his values on the customization objects")
    for kind, pkg_, data, ours, leaf, display, tags in DEFAULTS:
        d = f"{DEFS}.{leaf}"
        for prop, value in tags.items():
            c.tool("upk_set_tag", ours, prop, value)
        c.tool("upk_set_tag", ours, "MyDefinition", d + "|CustomizationDefinition")
        c.tool("upk_set_tag", d, "UsageFlags[0]", f"WillowGame.{USAGE}")
        c.tool("upk_set_tag", d, "ProfileEntryID", "300")
        c.tool("upk_set_tag", d, "DlcCustomizationSetDef", "None")
        for prop, text in (("CustomizationName", display), ("PackageName", ours.split(".")[0]),
                           ("CustomizationDataName", ours.split(".")[1])):
            c.tool("upk_set_str", d, prop, text)
            c.tool("upk_relayout")

    log("4c. his body's custom head / skin slots: his defaults, not TPS's")
    # BodyComposition.Attachments[54] / [55] (IDT_CustomHead / IDT_CustomSkin) named TPS's GD_DefaultCustoms_MainGame.
    # Enforcer.Head_Default / Skin_Default: unresolved (None) alone, but the Claptastic Voyage mod's CV_TPSBase_SF ships
    # that path with PackageName CD_Enforcer_Head_Default, a file BL2 lacks: "I/O failure operating on
    # 'CD_Enforcer_Head_Default_SF'" loading a Wilhelm save (2026-10-07)
    for slot, leaf in ((54, "Head_Default"), (55, "Skin_Default")):
        c.tool("upk_set_tag", BODY_CLASS, f"BodyComposition.Attachments[{slot}].Data.Object",
               f"{DEFS}.{leaf}|CustomizationDefinition")
    log("4d. his and Wolf's / Saint's dialog groups without a parent group, as BL2's player groups are")
    # TPS gives both ParentGroup GD_Dialog_NPC.Groups.DialogGroup_NPC; in BL2 that import binds to BL2's own NPC group
    # (122 events: NPC greetings, mission-giver lines, Claptrap mumbles, the Sanctuary NPC conversations; 52 NPC name
    # tags incl. Claptrap), TPS's is a 19-name trim. Every BL2 player group (Axton's, Zer0's, Gaige's) has none.
    # A tester heard Wilhelm "in" Claptrap's intro (2026-10-13): every event of his own group is a bark BL2's players
    # have too, so the inherited NPC set was the only story/NPC dialog reachable through him
    for group in DIALOG_GROUPS:
        c.tool("upk_set_tag", group + "|GearboxDialogGroup", "ParentGroup", "None")
    log("4b. BL2's enum values for TPS-only ones (tools/enum_audit.py: his body atlas group drew him flat green)")
    import enum_audit
    todo = enum_audit.fixes(c.cur)
    if todo:
        c.tool("upk_relayout")
        c.tool("upk_add_names", *sorted({new for _o, _p, new in todo}))
        c.tool("upk_relayout")
        for obj, prop, new in todo:
            c.tool("upk_set_tag", obj, prop, new)
        log("  " + ", ".join(f"{o.split('.')[-1]}.{p} -> {n}" for o, p, n in todo))

    log("5. dead bytes out, tables at the end")
    c.tool("upk_compact")
    c.tool("upk_relayout")
    log("6. Wolf's and Saint's ethereal materials' TPS shaders, converted to BL2's format (tools/wilhelm_shaders.py; "
        "after compact: absolute offsets)")
    import wilhelm_shaders
    import wilhelm_customs as wc
    shaded = os.path.join(WORK, "shaders.upk")
    # two TPS caches, merged (BL2 reads one per package): his streaming package's, then TPS Startup's for the effects
    # the gate copies from there (the Vengeance Cannon's muzzle flash, FX_CO_Wep_Laser; 2026-10-10)
    r = wilhelm_shaders.add_cache(c.cur, shaded, [TPS_STREAMING, wc.decompressed(wc.TPS_SOURCES["main"], "Startup")], log)
    if r["missing"]:
        raise SystemExit(f"drone materials without a shader map: {r['missing']}")
    out = os.path.join(WORK, OUT_NAME)
    shutil.copyfile(shaded, out)
    return out


def check(out: str) -> None:
    pkg = Pkg(out)
    paths = [pkg.full_path(j + 1) for j in range(len(pkg.exports))]
    tops = {p.split(".")[0] for p in paths}
    allowed = OWN_NAMESPACES | KEEP | set(RENAMED.values())
    stray = sorted(t for t in tops if t not in allowed and t != "SeekFreeShaderCache"     # the drones' (step 6)
                   and not t.startswith((COPY_PREFIX, "ObjectReferencer")))
    if stray:
        raise SystemExit(f"top-level names not of Wilhelm's own: {stray[:10]}")
    owned = [p for p in paths if p.lower() in LASERS_OWNED or p.lower().startswith(tuple(o + "." for o in LASERS_OWNED))]
    if owned:
        raise SystemExit(f"{len(owned)} export(s) at paths the lasers mod owns: {owned[:5]}")
    log(f"  lasers mod's paths: none exported ({', '.join(LASERS_OWNED)})")
    gaige = sorted(t for t in tops if any(k in t for k in ("Tulip", "Mechro")) and not t.startswith(COPY_PREFIX))
    if gaige:
        raise SystemExit(f"Gaige's namespaces still at her paths: {gaige}")
    renamed_imports = [pkg.full_path(-(i + 1)) for i in range(len(pkg.imports)) if COPY_PREFIX in pkg.full_path(-(i + 1))]
    if renamed_imports:
        raise SystemExit(f"{len(renamed_imports)} imports point under a renamed package (nothing has those paths): "
                         f"{renamed_imports[:5]}")
    for _, _, _, ours, leaf, display, tags in DEFAULTS:
        for want in (ours, f"{DEFS}.{leaf}"):
            if want not in paths:
                raise SystemExit(f"{want}: missing")
            log(f"  {want}: " + json.dumps({k: v for k, v in wi.export_props(pkg, pkg.find(want)).items()
                                             if not isinstance(v, (bytes, bytearray))}, default=str))
    for leaf in BASE_TEXTURES:
        tex = wi.export_props(pkg, pkg.find("Char_Co_Enforcer.Textures." + leaf, "Texture2D"))
        if tex.get("TextureFileCacheName"):
            raise SystemExit(f"{leaf} still streams from {tex.get('TextureFileCacheName')}")
    import enum_audit
    left = enum_audit.audit(out)
    if left:
        raise SystemExit(f"{len(left)} TPS-only enum value(s) BL2 cannot load: {left[:5]}")
    for group in DIALOG_GROUPS:
        parent = wi.export_props(pkg, pkg.find(group, "GearboxDialogGroup")).get("ParentGroup")
        if parent not in (None, "None"):
            raise SystemExit(f"{group}.ParentGroup = {parent} (BL2's NPC dialog would play through him)")
    marker = wi.export_props(pkg, pkg.find(PAWN)).get("LinkedOnDemandPackage")
    if marker != MARKER:
        raise SystemExit(f"{PAWN}.LinkedOnDemandPackage = {marker}")
    bad = []
    for j in range(len(pkg.exports)):
        p = paths[j]
        if not p.startswith(tuple(OWN_NAMESPACES) + tuple(RENAMED.values())):
            continue
        cls, sup, outer, name, size, off = pkg.exports[j]
        if pkg.class_of(j + 1) == "Class":
            continue
        hdr = 8 if wi.is_component(pkg.class_of(j + 1)) else 4
        try:
            end = wi._props_end(pkg, off + hdr, off + size)
            wi.read_props(pkg, off + hdr, end)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{p}: {e!r}")
    if bad:
        raise SystemExit(f"{len(bad)} exports do not parse: {bad[:5]}")
    for tool in ("upk_check_names", "upk_check_imports"):
        r = subprocess.run([sys.executable, os.path.join(UPK, tool + ".py"), out], capture_output=True, text=True)
        log("  " + r.stdout.strip().replace("\n", "\n  "))
    log(f"  {sum(t.startswith(COPY_PREFIX) for t in tops)} namespaces under {COPY_PREFIX}; own {sorted(tops & (OWN_NAMESPACES | set(RENAMED.values())))}; "
        f"kept {sorted(tops & KEEP)}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true")
    args = ap.parse_args()
    out = build()
    check(out)
    log(f"wrote {out} ({os.path.getsize(out) / 1e6:.1f} MB)")
    if args.install:
        import install
        install.install()


if __name__ == "__main__":
    main()
