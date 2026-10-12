"""
Wilhelm's heads and skins for BL2, built from TPS's (the Jack mod's build_customs.py, ported; 2026-10-03).

    python tools/wilhelm_customs.py table            -> tools/customs_table.json (every cosmetic, its profile index,
                                                        its unlock source; indices never change once given)
    python tools/wilhelm_customs.py heads [X ...]    -> work/customs/out/CD_Wilhelm_Head_<X>_SF.upk
    python tools/wilhelm_customs.py skins [X ...]    -> work/customs/out/CD_Wilhelm_Skin_<X>_SF.upk
    python tools/wilhelm_customs.py defs             -> work/customs/out/GD_Wilhelm_Customs.upk + Mods/Enforcer/customs_unlocks.json
    python tools/wilhelm_customs.py check            -> walk every built package (tags, MIC texture lists)
    python tools/wilhelm_customs.py all              -> table, heads, skins, defs, check

Sources: TPS's CD_Enforcer_<Kind>_<X>_SF (18 heads, 108 skins besides the defaults, in the base game and the
Marigold / Petunia / Crocus DLC folders; their Compat copies, no DLC purchase needed). Each package is a BL2 template
(Gaige's CD_Mechro_* file of the same kind) with:
  * its CustomizationData and CustomizationDefinition renamed to his (CD_Wilhelm_<Kind>_<X>.<data>,
    GD_AllCustoms_Wilhelm.Wilhelm.<Kind>_<X>), usage CustomizationUsage_ExtraPlayerE, his profile index (1100-1227,
    the character mod ID registry), no DLC set (a licence gate), TPS's name;
  * TPS's mesh / material instances / textures copied in; the mesh's native block fixed; every texture inlined
    byte-exact from TPS's cache (BL2's own caches are other files, and none of his ship); each instance's native
    tail replaced by the same-role Gaige instance's BL2-compiled one, his textures in its texture list;
  * a skin's base textures (his body / head DIFF, NORM, MASK) imported from GD_Wilhelm_SF, where they are inline;
    a DLC skin's own copy of a base texture (byte-identical top mip) imports the base one too;
  * everything left of the template (Gaige's mesh, materials, textures) moved under WilhelmCopy_, so a package loaded
    by path never shadows her objects (the Jack mod's black-Gaige lessons).

Unlocks: TPS keys each cosmetic to a reward slot (PlayerClassIdentifierDefinition.CharacterCustomizations, the same
78 keys for every Vault Hunter, plus each DLC's legacy class ids); Wilhelm's and Jack's share them. Jack's cosmetics
were mapped to BL2 reward pools with the user (the Jack mod's build_customs.UNLOCKS, reference/
customization-sources.md, 2026-09-16); each of Wilhelm's takes the BL2 source of the Jack cosmetic on its TPS key
(by name where TPS has no key: the always-unlocked colours, two heads, two Holodome skins).
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
UPK = os.path.join(HERE, "upktools")
sys.path.insert(0, HERE)
sys.path.insert(0, UPK)
import enum_audit                                   # noqa: E402
import wilhelm_inventory as wi                      # noqa: E402
from upk_dump_props import Pkg, is_component_class  # noqa: E402

TPS = wi.TPS_DEFAULT
BL2 = wi.BL2_DEFAULT
TPS_SOURCES = {"main": os.path.join(TPS, "WillowGame", "CookedPCConsole"),
               **{d: os.path.join(TPS, "DLC", d, "Compat", "Content") for d in ("Marigold", "Petunia", "Crocus")}}
TPS_TFC_DIRS = [os.path.join(TPS, "WillowGame", "CookedPCConsole")] + \
               [os.path.join(TPS, "DLC", d, "Compat", "Textures") for d in ("Marigold", "Petunia", "Crocus", "Quince")]
BL2_TULIP = os.path.join(BL2, "DLC", "Tulip", "Compat", "Content")
WORK = os.path.join(REPO, "work", "customs")
DEC = os.path.join(WORK, "dec")
OUT = os.path.join(WORK, "out")
TABLE = os.path.join(HERE, "customs_table.json")
KEYS = os.path.join(REPO, "work", "tps_customization_keys.json")
UNLOCKS_OUT = os.path.join(REPO, "Mods", "Enforcer", "customs_unlocks.json")

USAGE = "CustomizationUsage_ExtraPlayerE"
USAGE_IMPORT = f"WillowGame.{USAGE}|Core|Class"
PROFILE_INDEX_BASE, PROFILE_INDEX_MAX = 1100, 1227
DEF_PACKAGE, DEF_GROUP = "GD_AllCustoms_Wilhelm", "Wilhelm"
COPY_PREFIX = "WilhelmCopy_"
SHARED = {"Common_Materials", "GD_PhysicalMaterial_Flesh"}     # at their real paths in GD_Wilhelm_SF too
# texture imports a TPS skin may name that BL2 has at the same path, resident (Gaige's skins import them too)
BL2_SHARED_IMPORTS = ("Common_GunMaterials.Patterns.", "Common_GunMaterials.Logos.", "Common_Textures.Stub.")
HEAD_TEMPLATE = "CD_Mechro_Head_Mechro001_SF"
HEAD_DONOR = "CD_Heads_Mechro_Tulip.Materials.Mati_Mechro001"
SKIN_TEMPLATE_FALLBACK = "BlueA"
BASE_TEXTURE_PATH = "Char_Co_Enforcer.Textures"            # in GD_Wilhelm_SF, inline
BASE_TEXTURES = {"Body": {"p_Diffuse": "WilhelmBody_DIFF", "p_Normal": "WilhelmBody_NORM", "p_Masks": "WilhelmBody_MASK"},
                 "Head": {"p_Diffuse": "WilhelmHead_DIFF", "p_Normal": "WilhelmHead_NORM", "p_Masks": "WilhelmHead_MASK"}}
MAIN_PACKAGE = os.path.join(REPO, "work", "package", "GD_Wilhelm_SF.upk")

# ------------------------------------------------------------------ the Jack mod's unlock decisions
# (Mods/Doppelganger/build_customs.py UNLOCKS / SLOT_MACHINE / DEFAULT_UNLOCKED / EXTRA_KEYS, approved with the
# user 2026-09-16..25), keyed by Jack's leaves; Wilhelm's map onto them through the shared TPS keys.
MAIN_REWARDS = "GD_CustomItemPools_MainGame.Rewards."
JACK_UNLOCKS = {
    "Head_Jack005": ("Head1", 373), "Head_Jack003": ("Head6", 371), "Head_Jack002": ("Head7", 372),
    "Head_Jack006": ("Head9", 374), "Head_Jack007": ("Head8", 377), "Head_Jack008": ("Head2", 375),
    "Head_Jack009": ("Handsome", 380), "Head_Jack011": ("Head3", 376), "Head_Jack012": ("Head5", 370),
    "Skin_BL1": ("Borderlands1Skin", 367), "Skin_DigitalEd": ("MinecraftSkins", 366),
    "Skin_Cricket": ("GD_CustomItemPools_Sage.Rewards.SageSkin", 801),
    "Skin_BanditA": ("BanditCommon", 300), "Skin_BanditB": ("BanditUncommon", 301), "Skin_BanditC": ("BanditEpic", 302),
    "Skin_BlackA": ("Black", 303), "Skin_BlueA": ("BluePattern", 304), "Skin_BlueB": ("BlueBoldAccent", 305),
    "Skin_BlueC": ("BlueNinja", 306), "Skin_BlueD": ("BluePale", 307), "Skin_BlueE": ("BlueBold", 308),
    "Skin_CyanA": ("CyanPattern", 309), "Skin_CyanB": ("CyanBoldAccent", 310), "Skin_CyanC": ("CyanNinja", 311),
    "Skin_CyanD": ("CyanPale", 312), "Skin_CyanE": ("CyanBold", 313), "Skin_DahlA": ("DahlCommon", 314),
    "Skin_DahlB": ("DahlUncommon", 315), "Skin_DahlC": ("DahlEpic", 316), "Skin_GrayA": ("Gray", 318),
    "Skin_GreenA": ("GreenPattern", 319), "Skin_GreenB": ("GreenBoldAccent", 320), "Skin_GreenC": ("GreenNinja", 321),
    "Skin_GreenD": ("GreenPale", 322), "Skin_GreenE": ("GreenBold", 323), "Skin_HyperionA": ("HyperionCommon", 324),
    "Skin_HyperionB": ("HyperionUncommon", 325), "Skin_HyperionC": ("HyperionEpic", 326),
    "Skin_JakobsA": ("JakobsCommon", 327), "Skin_JakobsB": ("JakobsUncommon", 328), "Skin_JakobsC": ("JakobsEpic", 329),
    "Skin_MaliwanA": ("MaliwanCommon", 330), "Skin_MaliwanB": ("MaliwanUncommon", 331),
    "Skin_MaliwanC": ("MaliwanEpic", 332), "Skin_OrangeA": ("OrangePattern", 333),
    "Skin_OrangeB": ("OrangeBoldAccent", 334), "Skin_OrangeC": ("OrangeNinja", 335), "Skin_OrangeD": ("OrangePale", 336),
    "Skin_OrangeE": ("OrangeBold", 337), "Skin_PinkA": ("PinkPandoracorn", 338), "Skin_PinkB": ("PinkPale", 339),
    "Skin_PinkC": ("PinkNinja", 340), "Skin_PinkD": ("PinkBold", 341), "Skin_PurpleA": ("PurplePale", 342),
    "Skin_PurpleB": ("PurpleBold", 343), "Skin_PurpleC": ("PurpleNinja", 344), "Skin_PurpleD": ("PurpleDark", 345),
    "Skin_RedA": ("RedPattern", 346), "Skin_RedB": ("RedBoldAccent", 347), "Skin_RedC": ("RedNinja", 348),
    "Skin_RedD": ("RedPale", 349), "Skin_RedE": ("RedBold", 350), "Skin_TedioreA": ("TedioreCommon", 351),
    "Skin_TedioreB": ("TedioreUncommon", 352), "Skin_TedioreC": ("TedioreEpic", 353), "Skin_TorgueA": ("TorgueCommon", 354),
    "Skin_TorgueB": ("TorgueUncommon", 355), "Skin_TorgueC": ("TorgueEpic", 356), "Skin_VladofA": ("VladofCommon", 357),
    "Skin_VladofB": ("VladofUncommon", 358), "Skin_VladofC": ("VladofEpic", 359), "Skin_WhiteA": ("White", 360),
    "Skin_YellowA": ("YellowPattern", 361), "Skin_YellowB": ("YellowBoldAccent", 362), "Skin_YellowC": ("YellowNinja", 363),
    "Skin_YellowD": ("YellowPale", 364), "Skin_YellowE": ("YellowBold", 365),
    "Head_Ma_Jack08": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasHeads", 1703),
    "Head_Ma_Jack07": ("GD_CustomItemPools_Allium.Rewards.AlliumTGHeads", 1701),
    "Head_Ma_Jack02": ("GD_CustomItemPools_Aster.Rewards.AsterHead", 1200),
    "Head_JackPet": ("GD_CustomItemPools_Lobelia.Rewards.LobeliaHead", 1400),
    "Head_Ma_Jack01": ("GD_CustomItemPools_Orchid.Rewards.OrchidHeads", 600),
    "Head_Ma_Jack03": ("GD_CustomItemPools_Iris.Rewards.IrisHeads", 700),
    "Head_Ma_Jack04": ("GD_CustomItemPools_Sage.Rewards.SageHead", 800),
    "Skin_JackPet": ("GD_CustomItemPools_Lobelia.Rewards.LobeliaSkin", 1401),
    "Skin_Ma_Jack19": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasSkins", 1702),
    "Skin_MercDay": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasSkins", 1702),
    "Skin_Ma_Jack13": ("GD_CustomItemPools_Allium.Rewards.AlliumXmasSkins", 1702),
    "Skin_Ma_Jack18": ("GD_CustomItemPools_Allium.Rewards.AlliumTGSkins", 1700),
    "Skin_Ma_Jack06": ("GD_CustomItemPools_Allium.Rewards.AlliumTGSkins", 1700),
    "Skin_Ma_Jack07": ("GD_CustomItemPools_Allium.Rewards.AlliumTGSkins", 1700),
    "Skin_Ma_Jack15": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),
    "Skin_Pcorn": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),
    "Skin_Ma_Jack11": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),
    "Skin_Ma_Jack17": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800),
    "Skin_Ma_Jack16": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800),
    "Skin_Ma_Jack09": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800),
    "Skin_Ma_Jack05": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumEasterSkins", 1800),
    "Skin_Ma_Jack08": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),
    "Skin_Ma_Jack12": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),
    "Skin_Ma_Jack04": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),
    "Skin_MfrUnity": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),
    "Skin_Ma_Jack10": ("GD_CustomItemPools_Aster.Rewards.AsterSkin", 1201),
    "Skin_BHarvest": ("GD_CustomItemPools_Flax.Rewards.FlaxSkins", 1600),
    "Skin_Ma_Jack20": ("GD_CustomItemPools_Nasturtium.Rewards.NasturtiumVdaySkins", 1801),
}
JACK_SLOT_MACHINE = ("Skin_CyanB", "Skin_GreenC", "Skin_PinkB", "Skin_DahlB", "Skin_MaliwanB")
JACK_DEFAULT_UNLOCKED = ("Head_Jack001", "Head_Jack004", "Skin_Gearbox",
                         "Skin_BlueF", "Skin_BlueG", "Skin_BlueH", "Skin_CyanF", "Skin_CyanG", "Skin_CyanH",
                         "Skin_GreenF", "Skin_GreenG", "Skin_GreenH", "Skin_OrangeF", "Skin_OrangeG", "Skin_OrangeH",
                         "Skin_RedF", "Skin_RedG", "Skin_RedH", "Skin_YellowF", "Skin_YellowG", "Skin_YellowH")
# BL2 reward keys the character has no item of: an unclaimed key rolls the keyed pool's own contents (another
# character's head, the Jack mod 2026-09-22); each points at the nearest pool he does have
EXTRA_KEYS = {"Head4": (369, "Head5"), "Head10": (378, "Head9"), "MinecraftHeads": (379, "Head9"),
              "Gearbox": (317, "Gray"), "DigitalEdHeads": (381, "Head1"), "Borderlands1Head": (382, "Head1")}

# items, balances and pools (the definitions package), from Gaige's Tulip_Startup_SF
ITEMS_PACKAGE = "GD_Wilhelm_Items"
POOLS_PACKAGE = "GD_CustomItemPools_Wilhelm"
ITEMS_GROUP = "Wilhelm"
PRESENTATION = ITEMS_PACKAGE + ".AttributePresentation_Wilhelm"
TULIP_STARTUP = "Tulip_Startup_SF"
ITEM_TEMPLATES = {"head": ("GD_Mechro_Items_Tulip.Mechro.Head_Mechro001", "GD_Mechro_Items_Tulip.BalanceDefs.Mechro_Head_Mechro001"),
                  "skin": ("GD_Mechro_Items_Tulip.Mechro.Skin_BanditA", "GD_Mechro_Items_Tulip.BalanceDefs.Mechro_Skin_BanditA")}
POOL_TEMPLATE = "GD_CustomItemPools_tulip.Mechro.Head8"
DEFS_FILE = "GD_Wilhelm_Customs"


# ------------------------------------------------------------------ tool plumbing (the Jack mod's Build)
def run(tool, *args):
    r = subprocess.run([sys.executable, os.path.join(UPK, tool)] + [str(a) for a in args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise SystemExit(f"FAILED: {tool} {args}\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}")
    return r.stdout


class Build:
    """A chain of tool runs alternating between two work files; each step's output walked for misaligned exports
    when verify is on (the first one stops the build naming the step)."""

    def __init__(self, start, verify=True):
        os.makedirs(WORK, exist_ok=True)
        self.a, self.b = os.path.join(WORK, "a.upk"), os.path.join(WORK, "b.upk")
        shutil.copyfile(start, self.a)
        self.cur = self.a
        self.verify = verify

    def check(self, what):
        if self.verify:
            problems = tag_problems(Pkg(self.cur))
            if problems:
                raise SystemExit(f"after {what}: {len(problems)} export(s) off, first: {problems[0]}")

    def step(self, tool, *args, in_place=False):
        if in_place:
            r = run(tool, self.cur, *args)
            self.check(tool)
            return r
        out = self.b if self.cur == self.a else self.a
        if tool in ("upk_copy_exports.py", "upk_fix_bpd_tails.py", "upk_remap_mic_tail.py"):      # (ours, source, out, ...)
            r = run(tool, self.cur, args[0], out, *args[1:])
        else:
            r = run(tool, self.cur, out, *args)
        self.cur = out
        self.check(f"{tool} {' '.join(str(a) for a in args)[:80]}")
        return r

    def tag(self, path, tagpath, value):
        return self.step("upk_set_tag.py", path, tagpath, value)

    def int_tag(self, path, prop, value):
        """Set an int tag, inserting it when the template left it out (a default-valued tag is not serialized)."""
        out = self.b if self.cur == self.a else self.a
        r = subprocess.run([sys.executable, os.path.join(UPK, "upk_set_tag.py"), self.cur, out, path, prop, str(value)],
                           capture_output=True, text=True)
        if r.returncode == 0:
            self.cur = out
            return r.stdout
        self.names(prop, "IntProperty")
        res = self.step("upk_add_tag.py", path, prop, "Int", str(value))
        self.step("upk_relayout.py")
        return res

    def names(self, *ns):
        return self.step("upk_add_names.py", *ns)

    def rename_leftovers(self, own: set, template_file: str, file_name: str):
        """Every top-level package export not in `own` (nor a shared one GD_Wilhelm_SF has at its real path) under
        WilhelmCopy_; the template's export under its file's own name gets ours (a cooked file carries one under
        its own name, TPS's included; Gaige's left in would put a package of her file's name in memory)."""
        pkg = Pkg(self.cur)
        tops = sorted({pkg.full_path(j + 1) for j in range(len(pkg.exports))
                       if pkg.exports[j][2] == 0 and pkg.class_of(j + 1).split(".")[-1] == "Package"})
        moves = {t: COPY_PREFIX + t for t in tops
                 if t not in own and t not in SHARED and not t.startswith(COPY_PREFIX)}
        if template_file in moves:
            moves[template_file] = file_name
        if moves:
            self.names(*moves.values())
            self.step("upk_relayout.py")
            # imports of BL2 objects under these export stubs keep their real paths (upk_detach_imports.py)
            self.step("upk_detach_imports.py", ",".join(sorted(moves)))
            self.step("upk_relayout.py")
            self.step("upk_rename_export.py", *[f"{t}|Package|-|{new}" for t, new in moves.items()])
        return moves

    def finish(self, dst):
        # TPS-only enum values -> BL2's (tools/enum_audit.py: the EnfPet skin's own textures are in TPS's atlas group)
        todo = enum_audit.fixes(self.cur)
        if todo:
            self.step("upk_relayout.py")
            self.names(*sorted({new for _o, _p, new in todo}))
            self.step("upk_relayout.py")
            for obj, prop, new in todo:
                self.tag(obj, prop, new)
            print("   " + ", ".join(f"{o.split('.')[-1]}.{p} -> {n}" for o, p, n in todo))
        self.step("upk_compact.py")
        self.step("upk_relayout.py")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(self.cur, dst)


def decompressed(src_dir, name):
    """<src_dir>/<name>.upk inflated into the work dir once."""
    os.makedirs(DEC, exist_ok=True)
    return wi.inflate(os.path.join(src_dir, name + ".upk"), os.path.join(DEC, name + ".upk"))


def dump(path, obj):
    pkg = Pkg(path)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pkg.dump(pkg.find(obj))
    return buf.getvalue()


PRM = re.compile(r"ParameterName = '(\w+)'\s+ParameterValue -> (\S+)")


def mic_params(path, mic):
    return {m.group(1): m.group(2).replace("(import)", "") for m in PRM.finditer(dump(path, mic))}


def tag_problems(pkg):
    """Every export's tagged-property chain walked from its start: a name or type index out of range means the
    export data no longer line up with the export table (the Jack mod's build_customs.tag_problems)."""
    t, nn = pkg.t, len(pkg.names)
    problems = []
    for i in range(1, len(pkg.exports) + 1):
        _, _, _, _, size, off = pkg.exports[i - 1]
        if off < 0 or size < 0 or off + size > len(t):
            problems.append(f"{pkg.obj_path(i)}: export data {off}+{size} outside the {len(t)} B file")
            continue
        q = off + (8 if is_component_class(pkg.class_of(i)) else 4)
        end = off + size
        while q + 8 <= end:
            ni = struct.unpack_from("<i", t, q)[0]
            if not 0 <= ni < nn:
                problems.append(f"{pkg.obj_path(i)}: name index {ni} at +{q - off}")
                break
            if pkg.names[ni] == "None":
                break
            ti = struct.unpack_from("<i", t, q + 8)[0]
            if not 0 <= ti < nn:
                problems.append(f"{pkg.obj_path(i)}: type index {ti} at +{q + 8 - off}")
                break
            typ, psize = pkg.names[ti], struct.unpack_from("<i", t, q + 16)[0]
            q += 24 + (8 if typ in ("StructProperty", "ByteProperty") else 0) + (1 if typ == "BoolProperty" else psize)
    return problems


# ------------------------------------------------------------------ the table
def tps_packages():
    """[(kind, x, source dir)] of every non-default CD_Enforcer package."""
    out = []
    for src, d in TPS_SOURCES.items():
        for f in sorted(os.listdir(d)):
            m = re.match(r"CD_Enforcer_(Head|Skin)_(\w+)_SF\.upk$", f)
            if m and m.group(2) != "Default":
                out.append((m.group(1).lower(), m.group(2), src))
    return out


def tps_startups():
    base = decompressed(TPS_SOURCES["main"], "Startup")
    quince = decompressed(os.path.join(TPS, "DLC", "Quince", "Compat", "Content"), "Quince_Startup_SF")
    dlcs = {d: decompressed(TPS_SOURCES[d], f"{d}_Startup_SF") for d in ("Marigold", "Petunia", "Crocus")}
    return base, quince, dlcs


def key_join():
    """[(source, TPS key, reward pool, Wilhelm's CD packages, Jack's CD packages)] from both characters' class ids."""
    base, quince, dlcs = tps_startups()
    sources = [("main", base, {"Enforcer": "GD_PlayerClassId.Enforcer"}),
               ("main", quince, {"Doppel": "GD_QuincePackageDef.PlayerClassId.Doppel"})]
    for d, path in dlcs.items():
        sources.append((d, path, {c: f"GD_{d}PackageDef.LegacyPlayerClassIds.{c}" for c in ("Enforcer", "Doppel")}))
    pkgs, index = {}, {}
    for p in [base, quince, *dlcs.values()]:
        pkgs[p] = Pkg(p)
        for j in range(len(pkgs[p].exports)):
            index.setdefault(pkgs[p].full_path(j + 1), (p, j + 1))

    def props(path):
        if path not in index:
            return None
        p, j = index[path]
        try:
            return wi.export_props(pkgs[p], j)
        except Exception:  # noqa: BLE001
            return None

    def resolve(pool):
        out = []
        for bi in (props(pool) or {}).get("BalancedItems", []):
            bp = props(bi.get("InvBalanceDefinition")) or {}
            ip = props(bp.get("InventoryDefinition")) or {}
            dp = props(ip.get("CustomizationDef")) or {}
            if dp.get("PackageName"):
                out.append(dp["PackageName"])
        return out

    rows = {}
    for tag, path, classes in sources:
        for cls, cid in classes.items():
            for e in (props(cid) or {}).get("CharacterCustomizations", []):
                key = (tag, e.get("ItemPoolKey"), e.get("ItemPoolDefPath"))
                rows.setdefault(key, {})[cls] = resolve(e.get("CustomizationItemPool"))
    return [{"source": t, "key": k, "reward": r, "enforcer": v.get("Enforcer") or [], "doppel": v.get("Doppel") or []}
            for (t, k, r), v in sorted(rows.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0))]


def tps_names(base, dlc_packages):
    """CD package name -> TPS display name: base cosmetics' definitions live in TPS's Startup, DLC ones in their
    own packages."""
    names = {}
    for path in [base] + dlc_packages:
        p = Pkg(path)
        for j in range(len(p.exports)):
            if p.class_of(j + 1).split(".")[-1] == "CustomizationDefinition":
                pr = wi.export_props(p, j + 1)
                if pr.get("PackageName", "").startswith("CD_Enforcer_"):
                    names[pr["PackageName"]] = pr.get("CustomizationName")
    return names


def jack_leaf(our_leaf, tps_pkg, join):
    """The Jack cosmetic on the same TPS key (the same-named one when the key holds several), else the same name
    (Enf -> Jack): the always-unlocked ones have no key."""
    kind, x = our_leaf.split("_", 1)
    x = x.replace("Ma_Enf", "Ma_Jack").replace("EnfPet", "JackPet")
    x = re.sub(r"^Enf(\d+)$", r"Jack\1", x)
    by_name = f"{kind}_{x}"
    for r in join:
        if tps_pkg in r["enforcer"] and r["doppel"]:
            leaves = ["_".join(d.split("_")[2:]) for d in r["doppel"]]
            if by_name in leaves:
                return by_name
            k = r["enforcer"].index(tps_pkg)
            return leaves[k] if len(leaves) == len(r["enforcer"]) else leaves[0]
    return by_name


def build_table():
    if os.path.exists(KEYS):
        join = json.load(open(KEYS))
    else:
        join = key_join()
        json.dump(join, open(KEYS, "w"), indent=1)
    base, _, _ = tps_startups()
    packages = tps_packages()
    dlc_cd = [decompressed(TPS_SOURCES[s], f"CD_Enforcer_{k.title()}_{x}_SF") for k, x, s in packages if s != "main"]
    names = tps_names(base, dlc_cd)
    table = json.load(open(TABLE)) if os.path.exists(TABLE) else {}
    used = {int(r["index"]) for r in table.values()}
    nxt = PROFILE_INDEX_BASE
    for kind, x, d in sorted(packages, key=lambda t: (t[0] != "head", t[1])):
        leaf = f"{kind.title()}_{x}"
        tps_pkg = f"CD_Enforcer_{kind.title()}_{x}"
        row = table.get(leaf, {})
        if "index" not in row:
            while nxt in used:
                nxt += 1
            if nxt > PROFILE_INDEX_MAX:
                raise SystemExit("profile index range 1100-1227 exhausted")
            row["index"] = nxt
            used.add(nxt)
        jack = jack_leaf(leaf, tps_pkg, join)
        if jack in JACK_UNLOCKS:
            unlock = {"kind": "drop", "pool": JACK_UNLOCKS[jack][0], "key": JACK_UNLOCKS[jack][1]}
        elif jack in JACK_DEFAULT_UNLOCKED:
            unlock = {"kind": "default"}
        else:
            raise SystemExit(f"{leaf}: its Jack counterpart {jack} has no unlock decision")
        if jack in JACK_SLOT_MACHINE:
            unlock["slot_machine"] = True
        row.update({"leaf": leaf, "kind": kind, "x": x, "source": d, "tps_package": tps_pkg,
                    "package": f"CD_Wilhelm_{kind.title()}_{x}", "name": names.get(tps_pkg) or x, "jack": jack,
                    "unlock": unlock, "def": f"{DEF_PACKAGE}.{DEF_GROUP}.{leaf}"})
        table[leaf] = row
    json.dump(table, open(TABLE, "w"), indent=1)
    counts = {}
    for r in table.values():
        counts[r["unlock"]["kind"]] = counts.get(r["unlock"]["kind"], 0) + 1
    print(f"{TABLE}: {len(table)} cosmetics ({sum(r['kind'] == 'head' for r in table.values())} heads), "
          f"indices {min(int(r['index']) for r in table.values())}-{max(int(r['index']) for r in table.values())}, "
          f"unlocks {counts}, slot machine {sum(bool(r['unlock'].get('slot_machine')) for r in table.values())}")
    return table


# ------------------------------------------------------------------ heads
def tps_head_info(dec):
    pkg = Pkg(dec)
    mesh = mic = data = None
    textures = []
    for i in range(1, len(pkg.exports) + 1):
        cls = pkg.class_of(i).split(".")[-1]
        path = pkg.obj_path(i)
        if cls == "SkeletalMesh" and path.startswith("CD_Heads_"):
            mesh = path
        elif cls == "MaterialInstanceConstant" and path.startswith("CD_Heads_"):
            mic = path
        elif cls == "Texture2D" and path.startswith("CD_Heads_"):
            textures.append(path)
        elif cls == "CustomizationData_Head":
            data = path.split(".")[-1]
    if not (mesh and mic and textures and data):
        raise SystemExit(f"{dec}: mesh {mesh} mic {mic} textures {textures} data {data}")
    return mesh, mic, textures, data


def _param_texture_map(path, donor_mic, our_mic):
    """donor texture -> our texture, matched by parameter name (p_Diffuse etc.)."""
    a, b = mic_params(path, donor_mic), mic_params(path, our_mic)
    return {a[k]: b[k] for k in a if k in b and a[k] != b[k] and a[k] != "None" and b[k] != "None"}


def _own_tops(kind, pkg_name, copied_paths):
    tops = {pkg_name, DEF_PACKAGE} | {p.split(".")[0] for p in copied_paths}
    return tops


def _set_definition(b, row, data_leaf):
    d = row["def"]
    b.tag(d, "UsageFlags[0]", f"WillowGame.{USAGE}")
    b.int_tag(d, "ProfileEntryID", 300)
    b.int_tag(d, "ProfileEntryIndex", int(row["index"]))
    b.tag(d, "DlcCustomizationSetDef", "None")
    for prop, text in (("PackageName", row["package"]), ("CustomizationDataName", data_leaf),
                       ("CustomizationName", row["name"])):
        b.step("upk_set_str.py", d, prop, text)
    b.step("upk_relayout.py")


def build_head(row):
    src = decompressed(TPS_SOURCES[row["source"]], row["tps_package"] + "_SF")
    tpl = decompressed(BL2_TULIP, HEAD_TEMPLATE)
    mesh, mic, textures, data_leaf = tps_head_info(src)
    pkg_name, leaf = row["package"], row["leaf"]
    print(f"== {leaf}: {row['name']!r}, mesh {mesh.split('.')[-1]}, {len(textures)} textures, index {row['index']}")
    b = Build(tpl)
    b.step("upk_relayout.py")
    b.names(pkg_name, data_leaf, DEF_PACKAGE, DEF_GROUP, leaf, USAGE)
    b.step("upk_add_import.py", USAGE_IMPORT)
    b.step("upk_copy_exports.py", src, mesh, mic, *textures)
    b.step("upk_relayout.py")
    b.step("upk_fix_skelmesh_copy.py", src, mesh, f"--materials={mic}", in_place=True)
    b.step("upk_fix_texture_copy.py", src, *textures, in_place=True)
    for t in textures:
        b.step("upk_inline_from_tfc.py", t, *TPS_TFC_DIRS)
    b.step("upk_relayout.py")
    mapping = ",".join(f"{a}={c}" for a, c in _param_texture_map(b.cur, HEAD_DONOR, mic).items())
    b.step("upk_graft_tail.py", mic, HEAD_DONOR, *([f"--map={mapping}"] if mapping else []))
    b.step("upk_relayout.py")
    b.step("upk_rename_export.py",
           f"CD_Mechro_Head_Mechro001|Package|-|{pkg_name}",
           f"CD_Mechro_Head_Mechro001.Mechro001|CustomizationData_Head|-|{data_leaf}",
           f"GD_AllCustoms_Tulip|Package|-|{DEF_PACKAGE}",
           f"GD_AllCustoms_Tulip.Mechro|Package|-|{DEF_GROUP}",
           f"GD_AllCustoms_Tulip.Mechro.Head_Mechro001|CustomizationDefinition|-|{leaf}")
    data_path = f"{pkg_name}.{data_leaf}"
    b.tag(data_path, "HeadMesh", f"{mesh}|SkeletalMesh")
    _set_definition(b, row, data_leaf)
    b.rename_leftovers(_own_tops("head", pkg_name, [mesh, mic, *textures]), HEAD_TEMPLATE, pkg_name + "_SF")
    dst = os.path.join(OUT, f"{pkg_name}_SF.upk")
    b.finish(dst)
    print(f"   wrote {os.path.basename(dst)} ({os.path.getsize(dst):,} B)")
    return {"data": data_leaf}


# ------------------------------------------------------------------ skins
_base_hashes = None


def _top_mip_hash(pkg_path, tex_path):
    """sha1 of a texture's largest mip as stored (inline or from its .tfc)."""
    import upk_reinline_from_tps as rt
    pkg = Pkg(pkg_path)
    i = pkg.find(tex_path, "Texture2D")
    mips = rt.tps_mips(pkg, i, TPS_TFC_DIRS, {})
    return hashlib.sha1(mips[0][0]).hexdigest() if mips else None


def base_hashes():
    """Top-mip hashes of his six base textures (GD_Wilhelm_SF, inline)."""
    global _base_hashes
    if _base_hashes is None:
        _base_hashes = {}
        for role in BASE_TEXTURES.values():
            for leaf in role.values():
                _base_hashes[_top_mip_hash(MAIN_PACKAGE, f"{BASE_TEXTURE_PATH}.{leaf}")] = leaf
    return _base_hashes


def tps_skin_info(dec):
    pkg = Pkg(dec)
    mics, data, textures = {}, None, {}
    for i in range(1, len(pkg.exports) + 1):
        cls = pkg.class_of(i).split(".")[-1]
        path = pkg.obj_path(i)
        if cls == "CustomizationData_Skin":
            data = path.split(".")[-1]
            pr = wi.export_props(pkg, i)
            mics = {"Body": pr.get("BodyMaterial"), "Head": pr.get("HeadMaterial")}
        elif cls == "Texture2D":
            textures[path] = i
    if not data or None in mics.values():
        raise SystemExit(f"{dec}: mics {mics} data {data}")
    return mics, data, textures


def build_skin(row):
    x = row["x"]
    src = decompressed(TPS_SOURCES[row["source"]], row["tps_package"] + "_SF")
    tpl_x = x if os.path.isfile(os.path.join(BL2_TULIP, f"CD_Mechro_Skin_{x}_SF.upk")) else SKIN_TEMPLATE_FALLBACK
    tpl = decompressed(BL2_TULIP, f"CD_Mechro_Skin_{tpl_x}_SF")
    mics, data_leaf, tps_textures = tps_skin_info(src)
    tpl_mics = {"Body": f"CD_Skins_Mechro_Tulip.Mati_{tpl_x}_Body", "Head": f"CD_Skins_Mechro_Tulip.Mati_{tpl_x}_Head"}
    pkg_name, leaf = row["package"], row["leaf"]
    print(f"== {leaf}: {row['name']!r} on template {tpl_x}, data {data_leaf}, index {row['index']}")
    plan, extra, parents = {}, [], {}
    roles = dict(mics)
    src_pkg = Pkg(src)
    for role, mic in mics.items():
        parent = wi.export_props(src_pkg, src_pkg.find(mic)).get("Parent")
        j = next((k + 1 for k in range(len(src_pkg.exports)) if src_pkg.obj_path(k + 1) == parent), None)
        if j and src_pkg.class_of(j).split(".")[-1] == "MaterialInstanceConstant":
            # a chained instance: the parent's parameters are its defaults; the child gets them merged in and the
            # master as parent, the parent comes along as a role of its own (the Jack mod: 12 skins rendered flat)
            parents[role] = parent
            roles[role + "Parent"] = parent
            tpl_mics[role + "Parent"] = tpl_mics[role]
    hashes = base_hashes()
    for role, mic in roles.items():
        base_role = role.replace("Parent", "")
        tps = mic_params(src, mic)
        if role in parents:
            tps = {**mic_params(src, parents[role]), **tps}
        for pname, val in tps.items():
            leaf_name = val.split(".")[-1]
            if pname in BASE_TEXTURES[base_role] and val == "None":
                # an empty base slot is the base texture (the Jack mod's BASE_EQUIVALENT)
                plan[(role, pname)] = f"{BASE_TEXTURE_PATH}.{BASE_TEXTURES[base_role][pname]}"
            elif val == "None":
                continue
            elif pname in BASE_TEXTURES[base_role] and leaf_name in BASE_TEXTURES[base_role].values():
                plan[(role, pname)] = f"{BASE_TEXTURE_PATH}.{leaf_name}"
            elif val in tps_textures and pname in BASE_TEXTURES[base_role] and _top_mip_hash(src, val) in hashes:
                plan[(role, pname)] = f"{BASE_TEXTURE_PATH}.{hashes[_top_mip_hash(src, val)]}"
            elif val in tps_textures:
                # his decals too, inlined: the template's copies of BL2's stream from Gaige's cache, which a
                # package loaded by path from DLC/Wilhelm cannot reach (the Jack mod's black class mods)
                plan[(role, pname)] = val
                if val not in extra:
                    extra.append(val)
            elif val.startswith("Patterns."):
                # TPS's bare Patterns package is BL2's Common_GunMaterials.Patterns (the copier's --remap-imports)
                plan[(role, pname)] = f"Common_GunMaterials.Patterns.{leaf_name}"
            elif val.startswith(BL2_SHARED_IMPORTS):
                plan[(role, pname)] = val          # BL2 has it at the same path (Gaige's skins import it)
            else:
                raise SystemExit(f"{leaf}: {role} {pname} imports {val}, which this builder does not know in BL2")
    imports = [USAGE_IMPORT, "Char_Co_Enforcer|Core|Package", f"{BASE_TEXTURE_PATH}|Core|Package"] + \
              [f"{BASE_TEXTURE_PATH}.{leaf}|Engine|Texture2D" for role in BASE_TEXTURES.values() for leaf in role.values()]
    for target in plan.values():
        if target.startswith(BL2_SHARED_IMPORTS):
            imports.append(f"{target}|Engine|Texture2D")
    imports = list(dict.fromkeys(imports))
    # an own texture whose outer BL2 holds as an import here (TPS's Common_GunMaterials.Logos.FacePaint_SirenBanditEpic:
    # BL2 has the package, not the texture) is copied without that outer, landing at Logos.<leaf>; its namespace is
    # renamed in a prepared copy of the source first, so the source and ours agree on the texture's path
    tpl_pkg = Pkg(tpl)
    taken = {tpl_pkg.full_path(-(k + 1)) for k in range(len(tpl_pkg.imports))}
    for spec in imports:
        parts = spec.split("|")[0].split(".")
        taken |= {".".join(parts[:n]) for n in range(1, len(parts) + 1)}
    clash = sorted({t.split(".")[0] for t in extra
                    if any(".".join(t.split(".")[:n]) in taken for n in range(1, t.count(".") + 1))})
    if clash:
        moved = {top: "Enforcer_" + top for top in clash}
        prep = os.path.join(WORK, "src_prep")
        run("upk_relayout.py", src, prep + "_1.upk")
        run("upk_add_names.py", prep + "_1.upk", prep + "_2.upk", *moved.values())
        run("upk_relayout.py", prep + "_2.upk", prep + "_3.upk")
        run("upk_rename_export.py", prep + "_3.upk", prep + ".upk", *[f"{t}|Package|-|{n}" for t, n in moved.items()])
        src = prep + ".upk"
        own = set(extra)

        def mv(path):
            top = path.split(".")[0]
            return moved[top] + path[len(top):] if path in own and top in moved else path
        extra = [mv(t) for t in extra]
        plan = {k: mv(v) for k, v in plan.items()}
        print(f"   {', '.join(f'{a} -> {c}' for a, c in moved.items())} (own textures under a namespace BL2 imports)")
    b = Build(tpl)
    b.step("upk_relayout.py")
    b.names(pkg_name, data_leaf, DEF_PACKAGE, DEF_GROUP, leaf, USAGE, "Char_Co_Enforcer", "Textures",
            *sorted({v for r in BASE_TEXTURES.values() for v in r.values()}),
            *sorted({part for spec in imports for part in spec.split("|")[0].split(".")}))
    b.step("upk_add_import.py", *imports)
    b.step("upk_copy_exports.py", src, *dict.fromkeys(roles.values()), *extra,
           "--remap-imports=Patterns=Common_GunMaterials.Patterns")
    b.step("upk_relayout.py")
    for role, parent in parents.items():
        b.step("upk_mic_merge_parent.py", mics[role], parent)
        b.step("upk_relayout.py")
        b.tag(mics[role], "Parent", "Common_Materials.Player.Master_Player|Material")
        b.step("upk_relayout.py")
    if extra:
        b.step("upk_fix_texture_copy.py", src, *extra, in_place=True)
        for t in extra:
            b.step("upk_inline_from_tfc.py", t, *TPS_TFC_DIRS)
        b.step("upk_relayout.py")
    for role, mic in roles.items():
        ours = mic_params(b.cur, mic)
        for k, pname in enumerate(ours):
            want = plan.get((role, pname))
            if want and ours[pname] != want:
                b.tag(mic, f"TextureParameterValues[{k}].ParameterValue", want + "|Texture2D")
        donor_params = mic_params(b.cur, tpl_mics[role])
        mapping = {donor_params[pn]: plan[(role, pn)] for pn in donor_params
                   if (role, pn) in plan and donor_params[pn] != plan[(role, pn)] and donor_params[pn] != "None"}
        b.step("upk_graft_tail.py", mic, tpl_mics[role], *(["--map=" + ",".join(f"{a}={c}" for a, c in mapping.items())] if mapping else []))
        b.step("upk_relayout.py")
    b.step("upk_rename_export.py",
           f"CD_Mechro_Skin_{tpl_x}|Package|-|{pkg_name}",
           f"CD_Mechro_Skin_{tpl_x}.{tpl_x}|CustomizationData_Skin|-|{data_leaf}",
           f"GD_AllCustoms_Tulip|Package|-|{DEF_PACKAGE}",
           f"GD_AllCustoms_Tulip.Mechro|Package|-|{DEF_GROUP}",
           f"GD_AllCustoms_Tulip.Mechro.Skin_{tpl_x}|CustomizationDefinition|-|{leaf}")
    data_path = f"{pkg_name}.{data_leaf}"
    b.tag(data_path, "BodyMaterial", mics["Body"] + "|MaterialInstanceConstant")
    b.tag(data_path, "HeadMaterial", mics["Head"] + "|MaterialInstanceConstant")
    _set_definition(b, row, data_leaf)
    b.rename_leftovers(_own_tops("skin", pkg_name, [*roles.values(), *extra]), f"CD_Mechro_Skin_{tpl_x}_SF", pkg_name + "_SF")
    dst = os.path.join(OUT, f"{pkg_name}_SF.upk")
    b.finish(dst)
    shared = sum(v.startswith(BASE_TEXTURE_PATH) for v in plan.values())
    print(f"   wrote {os.path.basename(dst)} ({os.path.getsize(dst):,} B): {shared} base texture slot(s), "
          f"{len(extra)} own texture(s)")
    return {"data": data_leaf}


# ------------------------------------------------------------------ definitions, items, pools
def item_paths(leaf):
    return (f"{ITEMS_PACKAGE}.{ITEMS_GROUP}.{leaf}", f"{ITEMS_PACKAGE}.BalanceDefs.Wilhelm_{leaf}")


def pool_leaf(row):
    return row["unlock"]["pool"].split(".")[-1]


def build_defs(table):
    """GD_Wilhelm_Customs.upk: every definition of the table (the defaults stay in GD_Wilhelm_SF) under
    GD_AllCustoms_Wilhelm.Wilhelm: Gaige's Head_Mechro001 definition in the head template renamed to the first row,
    the rest cloned from it (a clone would leave hers behind as a stray definition with her usage, which the Jack mod
    had to bury); one item + balance per droppable cosmetic and one item pool per BL2 reward pool, from Gaige's
    Tulip_Startup_SF templates. Loaded by the mod at the first frame; the CD files' forced-export copies of the
    definitions then reuse these (a seekfree copy of a shared object at the SAME path, the Jack mod's rule)."""
    tpl = decompressed(BL2_TULIP, HEAD_TEMPLATE)
    rows = sorted(table.values(), key=lambda r: int(r["index"]))
    first = f"{DEF_PACKAGE}.{DEF_GROUP}.{rows[0]['leaf']}"
    b = Build(tpl)
    b.step("upk_relayout.py")
    b.names(DEF_PACKAGE, DEF_GROUP, USAGE, "CustomizationType_Skin", *sorted(r["leaf"] for r in rows))
    b.step("upk_add_import.py", USAGE_IMPORT, "WillowGame.CustomizationType_Skin|Core|Class")
    b.step("upk_rename_export.py",
           f"GD_AllCustoms_Tulip|Package|-|{DEF_PACKAGE}",
           f"GD_AllCustoms_Tulip.Mechro|Package|-|{DEF_GROUP}",
           f"GD_AllCustoms_Tulip.Mechro.Head_Mechro001|CustomizationDefinition|-|{rows[0]['leaf']}")
    specs = [f"{first}|CustomizationDefinition|{DEF_PACKAGE}.{DEF_GROUP}|{r['leaf']}" for r in rows[1:]]
    for k in range(0, len(specs), 20):
        b.step("upk_clone_exports.py", *specs[k:k + 20])
        b.step("upk_relayout.py")
    for r in rows:
        if r["kind"] == "skin":
            b.tag(r["def"], "CustomizationType", "WillowGame.CustomizationType_Skin")
        _set_definition(b, r, r["data"])
    drop = build_items(b, rows)
    b.rename_leftovers({DEF_PACKAGE, ITEMS_PACKAGE, POOLS_PACKAGE}, HEAD_TEMPLATE, DEFS_FILE)
    dst = os.path.join(OUT, DEFS_FILE + ".upk")
    b.finish(dst)
    print(f"wrote {dst} ({os.path.getsize(dst):,} B): {len(rows)} definitions, {len(drop)} unlock items")
    return dst


def build_items(b, rows):
    startup = decompressed(BL2_TULIP, TULIP_STARTUP)
    drop = [r for r in rows if r["unlock"]["kind"] == "drop"]
    groups = {}
    for r in drop:
        groups.setdefault(pool_leaf(r), []).append(r["leaf"])
    extra_pools = [ours for _key, ours in EXTRA_KEYS.values()]
    missing = [p for p in extra_pools if p not in groups]
    if missing:
        raise SystemExit(f"EXTRA_KEYS point at pools he has no item in: {missing}")
    b.names(ITEMS_PACKAGE, POOLS_PACKAGE, ITEMS_GROUP, "BalanceDefs", "AttributePresentation_Wilhelm",
            *sorted({f"Wilhelm_{r['leaf']}" for r in drop} | set(groups)))
    b.step("upk_copy_exports.py", startup, *ITEM_TEMPLATES["head"], *ITEM_TEMPLATES["skin"], POOL_TEMPLATE,
           "GD_Mechro_Items_Tulip.AttributePresentation_Mechro")
    b.step("upk_relayout.py")
    b.step("upk_rename_export.py",
           f"GD_Mechro_Items_Tulip|Package|-|{ITEMS_PACKAGE}",
           f"GD_Mechro_Items_Tulip.Mechro|Package|-|{ITEMS_GROUP}",
           f"GD_CustomItemPools_tulip|Package|-|{POOLS_PACKAGE}",
           f"GD_CustomItemPools_tulip.Mechro|Package|-|{ITEMS_GROUP}",
           "GD_Mechro_Items_Tulip.AttributePresentation_Mechro|AttributePresentationDefinition|-|AttributePresentation_Wilhelm")
    tpl_item = {k: f"{ITEMS_PACKAGE}.{ITEMS_GROUP}." + v[0].split(".")[-1] for k, v in ITEM_TEMPLATES.items()}
    tpl_bal = {k: f"{ITEMS_PACKAGE}.BalanceDefs." + v[1].split(".")[-1] for k, v in ITEM_TEMPLATES.items()}
    tpl_pool = f"{POOLS_PACKAGE}.{ITEMS_GROUP}." + POOL_TEMPLATE.split(".")[-1]
    first, renames = {}, []
    for r in drop:
        if r["kind"] not in first:
            first[r["kind"]] = r["leaf"]
            renames += [f"{tpl_item[r['kind']]}|UsableCustomizationItemDefinition|-|{r['leaf']}",
                        f"{tpl_bal[r['kind']]}|InventoryBalanceDefinition|-|Wilhelm_{r['leaf']}"]
    first_pool = next(iter(groups))
    renames.append(f"{tpl_pool}|ItemPoolDefinition|-|{first_pool}")
    b.step("upk_rename_export.py", *renames)
    specs = []
    for r in drop:
        if r["leaf"] != first[r["kind"]]:
            item0, bal0 = item_paths(first[r["kind"]])
            specs.append(f"{item0}|UsableCustomizationItemDefinition|{ITEMS_PACKAGE}.{ITEMS_GROUP}|{r['leaf']}")
            specs.append(f"{bal0}|InventoryBalanceDefinition|{ITEMS_PACKAGE}.BalanceDefs|Wilhelm_{r['leaf']}")
    for pool in groups:
        if pool != first_pool:
            specs.append(f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{first_pool}|ItemPoolDefinition|{POOLS_PACKAGE}.{ITEMS_GROUP}|{pool}")
    for k in range(0, len(specs), 24):
        b.step("upk_clone_exports.py", *specs[k:k + 24])
        b.step("upk_relayout.py")
    for r in drop:
        item, bal = item_paths(r["leaf"])
        b.tag(item, "CustomizationDef", f"{r['def']}|CustomizationDefinition")
        b.tag(item, "CustomPresentations[0]", PRESENTATION + "|AttributePresentationDefinition")
        b.tag(bal, "InventoryDefinition", item + "|UsableCustomizationItemDefinition")
        b.tag(bal, "DlcItemSet", "None")
    for pool, leaves in groups.items():
        path = f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{pool}"
        if len(leaves) > 1:
            b.step("upk_struct_array_dup.py", path, "BalancedItems", str(len(leaves)))
            b.step("upk_relayout.py")
        for k, leaf in enumerate(leaves):
            b.tag(path, f"BalancedItems[{k}].InvBalanceDefinition", item_paths(leaf)[1] + "|InventoryBalanceDefinition")
    b.step("upk_relayout.py")
    unlocks = {
        "pools": dict(
            {r["leaf"]: {"pool": (r["unlock"]["pool"] if "." in r["unlock"]["pool"] else MAIN_REWARDS + r["unlock"]["pool"]),
                         "key": r["unlock"]["key"], "ours": f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{pool_leaf(r)}"} for r in drop},
            **{f"BL2_{pool}": {"pool": MAIN_REWARDS + pool, "key": key, "ours": f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{ours}"}
               for pool, (key, ours) in EXTRA_KEYS.items()}),
        "items": {r["leaf"]: item_paths(r["leaf"])[0] for r in drop},
        "balances": {r["leaf"]: item_paths(r["leaf"])[1] for r in drop},
        "slot_machine": sorted({f"{POOLS_PACKAGE}.{ITEMS_GROUP}.{pool_leaf(r)}" for r in drop if r["unlock"].get("slot_machine")}),
        "default_unlocked": [r["leaf"] for r in rows if r["unlock"]["kind"] == "default"],
        "definitions": {r["leaf"]: r["def"] for r in rows},
        "presentation": PRESENTATION,
    }
    json.dump(unlocks, open(UNLOCKS_OUT, "w"), indent=1)
    print(f"   {len(drop)} unlock items/balances in {len(groups)} pools; {UNLOCKS_OUT}")
    return drop


# ------------------------------------------------------------------ check
def check(files=None):
    from upk_import_shadercache import Package
    from upk_fix_packed_mesh import trailer
    files = files or sorted(f for f in os.listdir(OUT) if f.endswith(".upk"))
    bad = 0
    for f in files:
        fp = os.path.join(OUT, f)
        pkg, p = Pkg(fp), Package(fp)
        problems = tag_problems(pkg)
        for i in range(1, len(pkg.exports) + 1):
            if pkg.class_of(i).split(".")[-1] == "MaterialInstanceConstant":
                _, _, tail = trailer(p, pkg.obj_path(i))
                n = struct.unpack_from("<i", tail, 32)[0]
                refs = struct.unpack_from(f"<{n}i", tail, 36) if 0 < n < 64 else ()
                if not refs or any(v == 0 or v > len(pkg.exports) or -v > len(pkg.imports) for v in refs):
                    problems.append(f"{pkg.obj_path(i)}: tail texture list {refs}")
                stray = [(k, v) for k in range(36 + 4 * n, len(tail) - 3, 4)
                         for v in [struct.unpack_from("<i", tail, k)[0]] if -len(pkg.imports) - 1 < v < 0]
                if stray:
                    problems.append(f"{pkg.obj_path(i)}: import-sized ints past the texture list {stray[:3]}")
                if not pkg.obj_path(i).startswith(COPY_PREFIX):
                    # what his materials draw: inline textures of this file, his base textures or BL2's patterns
                    # (imports, resident elsewhere); never a template copy (streams from Gaige's cache)
                    exports = {pkg.obj_path(j + 1) for j in range(len(pkg.exports))}
                    for pname, val in mic_params(fp, pkg.obj_path(i)).items():
                        if val == "None":
                            if pname in ("p_Diffuse", "p_Normal", "p_Masks"):
                                problems.append(f"{pkg.obj_path(i)}: {pname} empty")
                        elif val.startswith(COPY_PREFIX):
                            problems.append(f"{pkg.obj_path(i)}: {pname} on a template copy {val}")
                        elif val not in exports and not val.startswith((BASE_TEXTURE_PATH + ".",) + BL2_SHARED_IMPORTS):
                            problems.append(f"{pkg.obj_path(i)}: {pname} imports {val}")
            if pkg.class_of(i).split(".")[-1] == "CustomizationDefinition" and \
                    not pkg.obj_path(i).startswith(f"{DEF_PACKAGE}.{DEF_GROUP}."):
                problems.append(f"{pkg.obj_path(i)}: a definition outside his (a stray in someone's list)")
            if pkg.class_of(i).split(".")[-1] == "Texture2D" and not pkg.obj_path(i).startswith(COPY_PREFIX):
                tfc = wi.export_props(pkg, i).get("TextureFileCacheName")
                if tfc:
                    problems.append(f"{pkg.obj_path(i)}: still streams from {tfc}")
        tops = {pkg.full_path(j + 1).split(".")[0] for j in range(len(pkg.exports))}
        gaige = sorted(t for t in tops if any(k in t for k in ("Tulip", "Mechro")) and not t.startswith(COPY_PREFIX))
        if gaige:
            problems.append(f"Gaige's namespaces at her paths: {gaige}")
        stem = f[:-4]
        if stem not in tops:
            problems.append(f"no package export under the file's own name {stem}")
        problems += [f"TPS-only enum value {x}" for x in enum_audit.audit(fp)]
        renamed = [pkg.full_path(-(i + 1)) for i in range(len(pkg.imports)) if COPY_PREFIX in pkg.full_path(-(i + 1))]
        if renamed:
            problems.append(f"{len(renamed)} imports under a renamed package, e.g. {renamed[0]}")
        if problems:
            bad += 1
            print(f"{f}: " + "; ".join(problems[:4]))
    print(f"check: {len(files)} file(s), {bad} with problems")
    return bad


def main(argv):
    what = argv[0] if argv else "all"
    os.makedirs(OUT, exist_ok=True)
    if what == "table":
        build_table()
        return
    if what == "check":
        raise SystemExit(1 if check(argv[1:]) else 0)
    table = json.load(open(TABLE)) if os.path.exists(TABLE) and what != "all" else build_table()
    if what in ("heads", "skins", "all"):
        kinds = ["head", "skin"] if what == "all" else [what[:-1]]
        want = set(argv[1:])
        for kind in kinds:
            for leaf, row in sorted(table.items(), key=lambda kv: int(kv[1]["index"])):
                if row["kind"] != kind or (want and row["x"] not in want):
                    continue
                info = build_head(row) if kind == "head" else build_skin(row)
                row["data"] = info["data"]
                json.dump(table, open(TABLE, "w"), indent=1)
    if what in ("defs", "all"):
        missing = [r["leaf"] for r in table.values() if "data" not in r]
        if missing:
            raise SystemExit(f"build these first (their data leaf is unknown): {missing[:6]}")
        build_defs(table)
    if what == "all":
        raise SystemExit(1 if check() else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
