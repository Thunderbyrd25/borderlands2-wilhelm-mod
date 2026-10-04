"""
Repair NameProperty arrays that UPK Explorer copied with TPS name indices.

    python upk_fix_name_arrays.py <ours.upk> <tps_source.upk> <out.upk> [--dry]

For every export present in both packages, every ArrayProperty whose elements are 8-byte
FNames (count * 8 == body length, and the source reads as names) is compared element by
element; where ours differs it is rewritten in place with the source's names (added to our
name table first, so the file needs the tables-at-EOF layout only if names are missing;
run digijack_shadercache.py first to be safe). Found 2026-09-14: 20 exports, among them every
BehaviorProviderDefinition.ImplementedCustomEvents and FireMode_Merger's beam sockets
('L_WristBeam_Muzzle' had become 'Pawn_Mechromancer').
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_set_array_elem import walk  # noqa: E402
from upk_fix_archetypes import Table  # noqa: E402

# ArrayProperty<NameProperty> tags known in the imported content; an object-reference array of
# 2n refs is also 8n bytes long, so structure alone cannot tell them apart.
NAME_ARRAY_TAGS = {"ImplementedCustomEvents", "ClientEndPointSimulationSockets", "FireLocationSocketNames", "AttachmentPointNames",
                   "SocketNames", "StatusEffectSockets", "DefaultStatusEffectSockets", "BoneNames", "AltMuzzleFlashSockets", "GunSocket",
                   "Tags", "MorphNames", "SimpleAnimNames", "FootstepBones", "PartMeshNames", "TextureNames", "MaterialParameters"}
SKIP_CLASSES = ("Package", "Texture2D", "SkeletalMesh", "StaticMesh", "AnimSequence", "AnimSet", "Material",
                "MaterialInstanceConstant", "SwfMovie", "SoundNodeWave", "AkEvent", "AkBank", "ShaderCache")


def name_arrays(pkg, idx):
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    hits = []
    try:
        walk(pkg, off + hdr, off + size, "", hits)
    except Exception:
        return {}
    out = {}
    for path, ptype, body, blen in hits:
        if ptype != "ArrayProperty" or blen == 0 or blen % 8 or path.split(".")[-1].split("#")[0] not in NAME_ARRAY_TAGS:
            continue
        n = blen // 8
        vals = []
        ok = True
        for k in range(n):
            a, b = struct.unpack_from("<ii", pkg.t, body + 8 * k)
            if not (0 <= a < len(pkg.names)) or b < 0:
                ok = False
                break
            vals.append((pkg.names[a], b))
        if ok:
            out[path] = (body, vals)
    return out


def main(ours_path, src_path, out_path, dry):
    ours, src = Pkg(ours_path), Pkg(src_path)
    tab = Table(ours.t)
    data_end = max(e[5] + e[4] for e in ours.exports)
    op = {ours.full_path(i): i for i in range(1, len(ours.exports) + 1)}
    sp = {src.full_path(i): i for i in range(1, len(src.exports) + 1)}
    fixed = 0
    for path, oi in op.items():
        si = sp.get(path)
        if si is None or ours.class_of(oi).split(".")[-1] in SKIP_CLASSES:
            continue
        mine, theirs = name_arrays(ours, oi), name_arrays(src, si)
        for tag, (body, vals) in mine.items():
            tv = theirs.get(tag)
            if tv is None or len(tv[1]) != len(vals) or tv[1] == vals:
                continue
            # only arrays whose source values look like real names (letters), not numbers/garbage
            if not all(any(c.isalpha() for c in n) for n, _ in tv[1]):
                continue
            print(f"{path}.{tag}: {[n for n, _ in vals]} -> {[n for n, _ in tv[1]]}")
            fixed += 1
            if dry:
                continue
            for k, (n, num) in enumerate(tv[1]):
                if n not in tab.name_index:
                    # >=, not >: a compacted package puts the name table at exactly the byte the
                    # last export ends on, which is still "after the export data" (2026-09-22)
                    assert tab.no >= data_end, "a new name is needed: run digijack_shadercache.py first (tables must sit after the export data)"
                struct.pack_into("<ii", tab.t, body + 8 * k, tab.ensure_name(n), num)
    if dry:
        print(f"{fixed} array(s) would be rewritten")
        return
    tab.write_header()
    open(out_path, "wb").write(bytes(tab.t))
    print(f"{fixed} array(s) rewritten; wrote {out_path}")


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    main(a[0], a[1], a[2], "--dry" in sys.argv)
