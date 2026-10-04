"""
What Wilhelm is made of in the Pre-Sequel, and what of it Borderlands 2 cannot load.

    python tools/wilhelm_inventory.py [--tps <BorderlandsPreSequel folder>] [--bl2 <Borderlands 2 folder>]

Writes (nothing outside this repo):
  work/tps/GD_Enforcer_Streaming_SF.upk   Wilhelm's streaming package, inflated
  work/bl2/<script package>.upk           BL2's script packages, inflated (the class list)
  work/inventory.txt                      exports by class, top-level groups, the objects the port
                                          is built around, and every class BL2 does not have
  reference/wilhelm-skills.md             the four branches tier by tier: name, grades, text

A TPS-only class is fatal to load (the export's class import resolves to None): every one of them
needs a BL2 class instead, a stub (Jack's upk_neutralize.py -retype) or Python, before the
package can go into BL2.
"""
import argparse
import collections
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "upktools"))
import upkinflate                     # noqa: E402
from upk_dump_props import Pkg        # noqa: E402

TPS_DEFAULT = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
BL2_DEFAULT = r"D:\Steam\steamapps\common\Borderlands 2"
STREAMING = "GD_Enforcer_Streaming_SF"
SCRIPT_PACKAGES = ("Core", "Engine", "GameFramework", "GearboxFramework", "WillowGame", "AkAudio", "GFxUI",
                   "IpDrv", "OnlineSubsystemSteamworks")
KEY_CLASSES = (
    "WillowPlayerPawn", "BodyClassDefinition", "SkeletalMesh", "AnimSet", "WillowAnimTree", "AnimTree", "PhysicsAsset",
    "SkillTreeDefinition", "SkillTreeBranchDefinition", "SkillTreeBranchLayoutDefinition", "PersonalAssistActionSkill",
    "WillowAIPawn", "AIClassDefinition", "WillowAIDefinition", "AIPawnBalanceDefinition", "OzSupportDroneDefinition",
    "ProjectileDefinition", "GestaltSkeletalMeshDefinition", "OzVengeanceCannonWeaponTypeDefinition",
    "WeaponBalanceDefinition", "OzPlayerFlagDefinition", "PlayerEventProviderDefinition", "GearboxDialogGroup",
    "SwfMovie", "WillowOnDemandPackageMarker", "ResourcePoolDefinition", "CoordinatedEffectDefinition")
# native classes with no script export (every BL2 seekfree package has instances of them)
INTRINSIC = {("Core", "Package"), ("Engine", "StaticMesh"), ("Engine", "ShaderCache")}
BRANCH_ORDER =("Branch_Actionskill_Enforcer", "Branch_HunterKiller", "Branch_CyberCommando", "Branch_Dreadnought")
ATOMIC = {"Vector", "Rotator", "Color", "LinearColor", "Vector2D", "Guid", "Quat", "Box", "Matrix", "Plane"}


def inflate(src, dst):
    if not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(src):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(src, "rb") as fh:
            data = upkinflate.inflate_package(fh.read())
        with open(dst, "wb") as fh:
            fh.write(data)
    return dst


# ------------------------------------------------------------------ tagged properties as values
def read_props(pkg, p, end):
    out = {}
    t = pkg.t
    while p < end:
        name, p = pkg.fname(p)
        if name == "None":
            break
        ptype, p = pkg.fname(p)
        size, arr = struct.unpack_from("<ii", t, p)
        p += 8
        key = f"{name}[{arr}]" if arr else name
        if ptype == "StructProperty":
            sname, p = pkg.fname(p)
            out[key] = t[p:p + size] if sname in ATOMIC else read_props(pkg, p, p + size)
            p += size
        elif ptype == "BoolProperty":
            out[key] = bool(t[p])
            p += 1
        elif ptype == "ByteProperty":
            ename, q = pkg.fname(p)
            out[key] = pkg.fname(q)[0] if size == 8 else t[q]
            p += 8 + size
        elif ptype in ("ObjectProperty", "ComponentProperty", "InterfaceProperty", "ClassProperty"):
            out[key] = pkg.full_path(struct.unpack_from("<i", t, p)[0]) or None
            p += size
        elif ptype == "NameProperty":
            out[key] = pkg.fname(p)[0]
            p += size
        elif ptype == "StrProperty":
            out[key] = pkg.fstring(p)[0]
            p += size
        elif ptype == "FloatProperty":
            out[key] = struct.unpack_from("<f", t, p)[0]
            p += size
        elif ptype == "IntProperty":
            out[key] = struct.unpack_from("<i", t, p)[0]
            p += size
        elif ptype == "ArrayProperty":
            out[key] = read_array(pkg, p, size)
            p += size
        else:
            out[key] = t[p:p + size]
            p += size
    return out


def read_array(pkg, p, size):
    count = struct.unpack_from("<i", pkg.t, p)[0]
    body, blen = p + 4, size - 4
    if not count:
        return []
    if _tagged_at(pkg, body):
        items, q = [], body
        for _ in range(count):
            item = {}
            item_end = _props_end(pkg, q, body + blen)
            item = read_props(pkg, q, item_end)
            items.append(item)
            q = item_end
        return items
    if blen == 4 * count:              # object references (the arrays this tool reads)
        return [pkg.full_path(r) if -len(pkg.imports) <= r <= len(pkg.exports) else r
                for r in struct.unpack_from(f"<{count}i", pkg.t, body)]
    if blen == 8 * count:
        return [pkg.fname(body + 8 * k)[0] for k in range(count)]
    return pkg.t[body:body + blen]


def _tagged_at(pkg, p):
    try:
        n, _ = pkg.fname(p)
        if n == "None":
            return True
        ty, _ = pkg.fname(p + 8)
        return ty.endswith("Property")
    except (IndexError, struct.error):
        return False


def _props_end(pkg, p, end):
    """Offset just past the None that ends the tagged block starting at p."""
    t = pkg.t
    while p < end:
        name, p = pkg.fname(p)
        if name == "None":
            return p
        ptype, p = pkg.fname(p)
        size, _ = struct.unpack_from("<ii", t, p)
        p += 8
        if ptype == "StructProperty":
            p += 8
        elif ptype == "ByteProperty":
            p += 8
        elif ptype == "BoolProperty":
            p += 1
            continue
        p += size
    return p


def export_props(pkg, idx):
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    p = off + 4
    if is_component(pkg.class_of(idx)):
        p += 4
    return read_props(pkg, p, off + size)


def is_component(cls):
    from upk_dump_props import is_component_class
    return is_component_class(cls)


# ------------------------------------------------------------------ BL2's classes
def bl2_classes(bl2_root, work):
    have = set()
    for name in SCRIPT_PACKAGES:
        src = os.path.join(bl2_root, "WillowGame", "CookedPCConsole", name + ".upk")
        pkg = Pkg(inflate(src, os.path.join(work, "bl2", name + ".upk")))
        for j, (cls, sup, outer, oname, size, off) in enumerate(pkg.exports):
            if cls == 0 and outer == 0:
                have.add((name, oname))
    return have


def classes_used(pkg):
    """(script package, class) of every class the package's exports are instances of."""
    used = collections.Counter()
    for j in range(len(pkg.exports)):
        cls = pkg.exports[j][0]
        if cls < 0:
            used[tuple(pkg.full_path(cls).split(".")[-2:])] += 1
    return used


# ------------------------------------------------------------------ skills
def read_int_file(path):
    """[Section] -> {key: value} from a UTF-16 .int file."""
    out, sect = {}, None
    if not os.path.exists(path):
        return out
    raw = open(path, "rb").read()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp1252")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            sect = line[1:-1]
            out.setdefault(sect, {})
        elif sect and "=" in line:
            k, v = line.split("=", 1)
            out[sect][k.strip()] = v.strip().strip('"')
    return out


def skills_markdown(pkg, loc):
    lines = ["# Wilhelm's skill trees", "",
             "Generated by `tools/wilhelm_inventory.py` from the Pre-Sequel's `GD_Enforcer_Streaming_SF.upk` (the tree, "
             "names, grades, built-in text) and `WillowGame/Localization/INT/GD_Enforcer_Skills.int` (text that "
             "overrides it). Codename **Enforcer**; skills live under `GD_Enforcer_Skills.<Tree>.<Skill>`.", "",
             "Text is TPS's own, `[skill]` markup intact (paste-ready for a `SkillDescription`). "
             "\"Cyborg Augmentation\" skills also switch a body part on (the BodyComposition switches; see "
             "docs/wilhelm-port.md).", ""]
    branches = {}
    for j in range(len(pkg.exports)):
        if pkg.class_of(j + 1).endswith("SkillTreeBranchDefinition"):
            branches[pkg.obj_path(j + 1).split(".")[-1]] = j + 1
    for bname in BRANCH_ORDER + tuple(b for b in branches if b not in BRANCH_ORDER):
        if bname not in branches:
            continue
        bp = export_props(pkg, branches[bname])
        lines += [f"## {bp.get('BranchName') or bname}", "", f"`GD_Enforcer_Skills.SkillTree.{bname}`", ""]
        for tier_no, tier in enumerate(bp.get("Tiers", [])):
            unlock = tier.get("PointsToUnlockNextTier", "")
            lines.append(f"### Tier {tier_no + 1} (next tier after {unlock} points)" if unlock != "" else f"### Tier {tier_no + 1}")
            lines.append("")
            for spath in tier.get("Skills", []):
                if not isinstance(spath, str):
                    continue
                try:
                    sidx = pkg.find(spath)
                except SystemExit:
                    lines.append(f"- `{spath}` (not an export of this package)")
                    continue
                sp = export_props(pkg, sidx)
                leaf = ".".join(spath.split(".")[1:])
                over = loc.get(f"{leaf} SkillDefinition", {})
                text = over.get("SkillDescription") or sp.get("SkillDescription", "")
                name = over.get("SkillName") or sp.get("SkillName", spath.split(".")[-1])
                grade = sp.get("MaxGrade", 1)
                tracked = sp.get("TrackedSkillType")
                extra = f", {tracked}" if tracked and tracked != "TRACKEDSKILL_None" else ""
                lines.append(f"- **{name}** (`{spath.split('.')[-1]}`, max grade {grade}{extra}): `{text}`")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tps", default=TPS_DEFAULT)
    ap.add_argument("--bl2", default=BL2_DEFAULT)
    args = ap.parse_args()
    work = os.path.join(REPO, "work")
    src = os.path.join(args.tps, "WillowGame", "CookedPCConsole", STREAMING + ".upk")
    pkg = Pkg(inflate(src, os.path.join(work, "tps", STREAMING + ".upk")))

    out = [f"{STREAMING}: {len(pkg.exports)} exports, {len(pkg.imports)} imports, {len(pkg.names)} names", ""]
    by_class = collections.Counter(pkg.class_of(j + 1).split(".")[-1] for j in range(len(pkg.exports)))
    tops = collections.Counter(pkg.obj_path(j + 1).split(".")[0] for j in range(len(pkg.exports)))
    out.append("== top-level groups (exports)")
    out += [f"  {n:6d} {k}" for k, n in tops.most_common()]
    out += ["", "== key objects"]
    for cls in KEY_CLASSES:
        paths = [pkg.obj_path(j + 1) for j in range(len(pkg.exports)) if pkg.class_of(j + 1).split(".")[-1] == cls]
        if paths:
            out.append(f"  {cls} ({len(paths)})")
            out += [f"      {p}" for p in paths]

    have = bl2_classes(args.bl2, work)
    used = classes_used(pkg)
    missing = sorted(k for k in used if k not in have and k not in INTRINSIC)
    out += ["", f"== classes BL2 does not have ({len(missing)} of {len(used)} used)"]
    for spkg, cls in missing:
        paths = [pkg.obj_path(j + 1) for j in range(len(pkg.exports)) if pkg.class_of(j + 1) == f"{spkg}.{cls}"]
        out.append(f"  {spkg}.{cls}  x{used[(spkg, cls)]}")
        out += [f"      {p}" for p in paths[:12]]
        if len(paths) > 12:
            out.append(f"      ... {len(paths) - 12} more")
    out += ["", "== exports by class"]
    out += [f"  {n:6d} {k}" for k, n in by_class.most_common()]

    with open(os.path.join(work, "inventory.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    loc = read_int_file(os.path.join(args.tps, "WillowGame", "Localization", "INT", "GD_Enforcer_Skills.int"))
    with open(os.path.join(REPO, "reference", "wilhelm-skills.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(skills_markdown(pkg, loc))
    print(f"work/inventory.txt, reference/wilhelm-skills.md written; {len(missing)} TPS-only classes")


if __name__ == "__main__":
    main()
