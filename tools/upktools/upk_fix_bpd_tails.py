"""
Remap the native tail of imported BehaviorProviderDefinitions.

    python upk_fix_bpd_tails.py <ours.upk> <tps source.upk> <out.upk> [--dry]

UPK Explorer remaps object references and names only inside the tagged
properties. A (AI)BehaviorProviderDefinition also carries a NATIVE block after
them: one record per variable of every BehaviorSequences[].VariableData entry,
in order, laid out by variable type (measured on TPS and BL2 providers, 2026-09-12):

    BVAR_Attribute      5 ints  flags, float BaseValueConstant, obj BaseValueAttribute,
                                obj InitializationDefinition, float BaseValueScaleConstant
    BVAR_InstanceData   3 ints  int, FName (index, number)
    BVAR_BinaryMath     3 ints
    BVAR_Object         1 int   obj
    BVAR_Float / Int / Bool     1 int
    BVAR_NamedVariable  0
    BVAR_Vector         3 floats

Imported providers kept TPS's object indices ("Bad import index 976/957" on the
menu, ProjectileDamage reading as Weapon_Is_Vladof) and TPS's name indices
('Self' reading as 'SkillIcon-Company_Man') in that block. For every provider
whose path also exists in the TPS file, this walks both tails in lockstep and
rewrites each reference / name to our file's index for the same object / name.
Objects our file does not have become None (listed). Sizes never change.
"""
import contextlib
import io
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402

# BVAR_DirectionVector: FName (DIRECTION_*), int, 9 zeros (54 records in TPS/BL2/Marigold). As 12 plain ints the
# name stayed the source index: "Bad name index 1885/1534" (lasers mod, 2026-11-21).
RECORD = {"BVAR_Attribute": ("i", "f", "o", "o", "f"), "BVAR_InstanceData": ("i", "n", "n0"), "BVAR_BinaryMath": ("i", "i", "i"),
          "BVAR_Object": ("o",), "BVAR_Float": ("f",), "BVAR_Int": ("i",), "BVAR_Bool": ("i",), "BVAR_NamedVariable": (),
          "BVAR_Vector": ("f", "f", "f"),     # measured 2026-09-13 on BL2's Projectile_GenericGrenade provider (140 B tail, 5 vectors)
          "BVAR_UnaryMath": ("i", "i"), "BVAR_AllPlayers": (),
          "BVAR_DirectionVector": ("n", "n0") + tuple("i" * 10)}   # 48 B, from Gaige's ActionSkill_DeathTrap provider (164 B tail, 2026-09-13)   # from the size deltas of TPS's Accountability/Delegation/Commitment providers


def tagged_end(pkg, idx):
    e = pkg.exports[idx - 1]
    with contextlib.redirect_stdout(io.StringIO()):
        return pkg.props(e[5] + 4, e[5] + e[4], "")


def var_types(pkg, idx):
    """Variable types of every sequence, in serialization order (from the dump text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        pkg.dump(idx)
    txt = buf.getvalue()
    types = []
    for chunk in txt.split("VariableData : array[")[1:]:
        body = chunk.split("ConsolidatedOutputLinkData")[0]
        types.extend(re.findall(r"Type : EBehaviorVariableType = (\w+)", body))
    return types


def main(src, tps_path, out, dry=False):
    ours, tps = Pkg(src), Pkg(tps_path)
    data = bytearray(ours.t)
    our_paths = {ours.obj_path(j + 1): j + 1 for j in range(len(ours.exports))}
    our_imports = {ours.obj_path(-(i + 1)).replace("(import)", ""): -(i + 1) for i in range(len(ours.imports))}
    our_leaf = {}
    for path, idx in list(our_paths.items()) + list(our_imports.items()):
        our_leaf.setdefault(path.split(".")[-1], []).append(idx)
    name_index = {n: i for i, n in enumerate(ours.names)}
    tps_paths = {tps.obj_path(j + 1): j + 1 for j in range(len(tps.exports))}

    def map_obj(v):
        if v == 0:
            return 0, None
        path = tps.obj_path(v).replace("(import)", "")
        if path in our_paths:
            return our_paths[path], None
        if path in our_imports:
            return our_imports[path], None
        cands = our_leaf.get(path.split(".")[-1], [])
        if len(cands) > 1:
            # same group name (SkillGradeModifiers.Bolster vs Hero.Bolster): keep the matching group
            group = path.split(".")[-2] if "." in path else ""
            narrowed = [c for c in cands if (ours.obj_path(c).replace("(import)", "").split(".")[-2:-1] or [""])[0].endswith(group)]
            if len(narrowed) == 1:
                cands = narrowed
        if len(cands) == 1:
            return cands[0], f"by leaf: {path} -> {ours.obj_path(cands[0])}"
        return 0, f"NONE for {path}" + (f" (ambiguous {len(cands)}: {[ours.obj_path(c) for c in cands]})" if cands else "")

    fixed = skipped = 0
    notes = []
    missing_names = set()
    for j in range(len(ours.exports)):
        if not ours.class_of(j + 1).endswith("BehaviorProviderDefinition"):
            continue
        path = ours.obj_path(j + 1)
        if path not in tps_paths:
            continue
        oi, ti = j + 1, tps_paths[path]
        oe, te = ours.exports[oi - 1], tps.exports[ti - 1]
        if oe[4] != te[4]:
            notes.append(f"{path}: size differs ({oe[4]} vs {te[4]}), skipped")
            skipped += 1
            continue
        o_start, t_start = tagged_end(ours, oi), tagged_end(tps, ti)
        o_len, t_len = oe[5] + oe[4] - o_start, te[5] + te[4] - t_start
        if o_start - oe[5] != t_start - te[5] or o_len != t_len:
            notes.append(f"{path}: tagged section lengths differ, skipped")
            skipped += 1
            continue
        if o_len == 0:
            continue
        if ours.t[o_start:o_start + o_len] != tps.t[t_start:t_start + t_len]:
            notes.append(f"{path}: tail already differs from TPS (remapped before?), skipped")
            skipped += 1
            continue
        types = var_types(tps, ti)
        expected = sum(len(RECORD.get(t, ())) for t in types) * 4
        unknown = [t for t in types if t not in RECORD]
        if unknown or expected != t_len:
            notes.append(f"{path}: layout mismatch (tail {t_len} B, expected {expected} B, unknown types {unknown}), skipped")
            skipped += 1
            continue
        p = 0
        changes = 0
        for t in types:
            for kind in RECORD[t]:
                at = o_start + p
                v = struct.unpack_from("<i", tps.t, t_start + p)[0]
                if kind == "o":
                    w, note = map_obj(v)
                    if note:
                        notes.append(f"{path}: {note}")
                    struct.pack_into("<i", data, at, w)
                    changes += (w != v)
                elif kind == "n":
                    name = tps.names[v]
                    if name in name_index:
                        struct.pack_into("<i", data, at, name_index[name])
                        changes += (name_index[name] != v)
                    else:
                        missing_names.add(name)
                p += 4
        fixed += 1
        print(f"  fixed {path}: {len(types)} variables, {changes} values rewritten")
    for n in notes:
        print("   note:", n)
    print(f"{fixed} provider(s) remapped, {skipped} skipped; names our file lacks: {sorted(missing_names)}")
    if missing_names:
        raise SystemExit("add the missing names first (the name table must grow)")
    if not dry:
        open(out, "wb").write(bytes(data))
        print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], "--dry" in sys.argv)
