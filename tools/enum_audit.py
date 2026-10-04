"""
TPS-only enum values in a built package (2026-10-03). A byte-enum tag whose value name BL2's script does not have
loads as an invalid byte. Found on Wilhelm's body textures: LODGroup = TEXTUREGROUP_WorldAtlas (a group TPS added to
its Engine) left his body at a tiny mip, flat and glowing Master_Player's default green emissive, at the class select;
his head's textures (Character groups) were fine.

    python tools/enum_audit.py <package.upk> [...]      list the TPS-only values left (exit 1 if any)

fixes(path) -> [(export path, property, BL2 value)] for the values this port replaces (run while building);
audit(path) -> every TPS-only value left (run on the built file: anything there is a problem).
Known: the body atlas group -> BL2's character group of the texture's role; TPS's artifact gear likeness ->
LOOKLIKE_OffhandWeapon (always empty on a player without an offhand gun: hidden, as BL2 has no artifact likeness).
WillowAnimNode_WeaponRecoil.WeaponSlot (EWeaponSlotType) and ParticleSystem.MinimumPhysXLevelOverride are not BL2
properties at all: the tags are skipped on load.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "upktools"))
import wilhelm_inventory as wi                      # noqa: E402
from upk_dump_props import Pkg, is_component_class  # noqa: E402

REPO = os.path.dirname(HERE)
SCRIPT_PACKAGES = ("Core", "Engine", "GameFramework", "GearboxFramework", "WillowGame", "GFxUI", "AkAudio", "IpDrv")
SKIP_PREFIX = "WilhelmCopy_"
# properties BL2's class does not have: the tag is skipped on load (by its size), its value never read.
# MinimumPhysXLevelOverride: TPS's ParticleSystem PhysX-level gate (Wolf's rocket particles); BL2's script has
# neither the property nor its enum
IGNORED = {("WeaponSlot", "EWeaponSlotType"), ("MinimumPhysXLevelOverride", "EParticleSystemOveridePhysXLevel")}
_names = None


def bl2_names() -> set:
    """Every name in BL2's script packages (inflated into work/bl2 once)."""
    global _names
    if _names is None:
        _names = set()
        for name in SCRIPT_PACKAGES:
            src = os.path.join(wi.BL2_DEFAULT, "WillowGame", "CookedPCConsole", name + ".upk")
            _names |= set(Pkg(wi.inflate(src, os.path.join(REPO, "work", "bl2", name + ".upk"))).names)
    return _names


def _known(value: str, known: set) -> bool:
    """An FName with a number reads as Base_N but is stored as (Base, N+1): BTIMER_2 is the name BTIMER, number 3
    (the enum's generated members); the base being one of BL2's names is enough."""
    if value in known:
        return True
    base, sep, num = value.rpartition("_")
    return bool(sep) and num.isdigit() and not num.startswith("0") and base in known


def _texture_group(leaf: str) -> str:
    low = leaf.lower()
    if any(k in low for k in ("norm", "_nrm", "normal")):
        return "TEXTUREGROUP_CharacterNormalMap"
    if any(k in low for k in ("mask", "_msk", "spec")):
        return "TEXTUREGROUP_CharacterSpecular"
    return "TEXTUREGROUP_Character"


def _replacement(path: str, prop: str, value: str):
    if prop == "LODGroup" and value == "TEXTUREGROUP_WorldAtlas":
        return _texture_group(path.split(".")[-1])
    if prop == "LikenessOf" and value == "LOOKLIKE_EquipedArtifactMod":
        return "LOOKLIKE_OffhandWeapon"
    return None


def _walk(pkg, p, end, out, top=True):
    """(property, enum, value, top-level?) of every 8-byte byte-enum tag, structs and struct arrays included."""
    t = pkg.t
    while p + 8 <= end:
        name, p = pkg.fname(p)
        if name == "None":
            return p
        ptype, p = pkg.fname(p)
        size, _arr = struct.unpack_from("<ii", t, p)
        p += 8
        if ptype == "StructProperty":
            sname, p = pkg.fname(p)
            if sname not in wi.ATOMIC:
                try:
                    _walk(pkg, p, p + size, out, False)
                except Exception:  # noqa: BLE001
                    pass
            p += size
        elif ptype == "BoolProperty":
            p += 1
        elif ptype == "ByteProperty":
            enum, q = pkg.fname(p)
            if size == 8:
                out.append((name, enum, pkg.fname(q)[0], top))
            p += 8 + size
        elif ptype == "ArrayProperty":
            n = struct.unpack_from("<i", t, p)[0]
            q = p + 4
            if n and wi._tagged_at(pkg, q):
                for _ in range(n):
                    try:
                        q = _walk(pkg, q, p + size, out, False)
                    except Exception:  # noqa: BLE001
                        break
            p += size
        else:
            p += size
    return p


def tps_only(path: str) -> list:
    """[(export path, property, enum, value, top-level?)] whose value name BL2's script lacks."""
    known = bl2_names()
    pkg = Pkg(path)
    out = []
    for j in range(1, len(pkg.exports) + 1):
        obj = pkg.obj_path(j)
        if obj.startswith(SKIP_PREFIX) or pkg.class_of(j) == "Class":
            continue
        _, _, _, _, size, off = pkg.exports[j - 1]
        found = []
        try:
            _walk(pkg, off + (8 if is_component_class(pkg.class_of(j)) else 4), off + size, found)
        except Exception:  # noqa: BLE001
            continue
        out += [(obj, prop, enum, value, top) for prop, enum, value, top in found
                if not _known(value, known) and (prop, enum) not in IGNORED]
    return out


def fixes(path: str) -> list:
    """[(export path, property, BL2 value)] for the top-level TPS-only values this port knows how to replace."""
    out = []
    for obj, prop, _enum, value, top in tps_only(path):
        new = _replacement(obj, prop, value)
        if top and new:
            out.append((obj, prop, new))
    return out


def audit(path: str) -> list:
    """Every TPS-only value left, as text: in a built package each one is a problem (fixes() covered or not)."""
    return [f"{obj}.{prop} = {value} ({enum}{'' if top else ', nested'})"
            for obj, prop, enum, value, top in tps_only(path)]


if __name__ == "__main__":
    bad = 0
    for f in sys.argv[1:]:
        left = [f"{o}.{p} = {v}" for o, p, _e, v, _t in tps_only(f)]
        bad += bool(left)
        print(f"{os.path.basename(f)}: {len(left)} TPS-only enum value(s)" + (": " + "; ".join(left[:6]) if left else ""))
    raise SystemExit(1 if bad else 0)
