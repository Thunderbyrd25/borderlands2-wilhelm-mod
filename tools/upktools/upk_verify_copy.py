"""
Audit copied exports against their source: every object reference in the tagged block must point at
the object of the same (import-remapped) path, or at None with a reason.

    python upk_verify_copy.py <ours.upk> <source.upk> [--remap-imports=A=B,...] [--prefix=GD_Quince_ClassMods,...] [--all]

Walks the source export's tagged block (the copy has the same layout: names and references are
fixed-width) and reads our value at each object slot; single ObjectProperty slots, struct members,
and 4-byte-per-element arrays the catalogue (object_arrays.json) calls object arrays. Written after
the v70 class-mod copies turned out to have kept TPS's raw indices in TitleList/PrefixList/
CustomPresentations (arrays the copier's hand list did not cover) -> "TitleList = ParticleModuleSpawn".
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_copy_exports import ARRAY_KINDS, ATOMIC, OBJECT_ARRAYS  # noqa: E402
from upk_dump_props import Pkg, is_component_class  # noqa: E402


def object_slots(names, data, p, end, where, out):
    """Append (where, position, value) for every object reference in a tagged block; return the end."""
    while p + 8 <= end:
        pname = names[struct.unpack_from("<i", data, p)[0]]
        if pname == "None":
            return p + 8
        ptype = names[struct.unpack_from("<i", data, p + 8)[0]]
        psize, arr = struct.unpack_from("<ii", data, p + 16)
        q = p + 24
        if ptype == "StructProperty":
            sname = names[struct.unpack_from("<i", data, q)[0]]
            q += 8
            if sname not in ATOMIC:
                object_slots(names, data, q, q + psize, where + "." + pname, out)
            q += psize
        elif ptype == "ByteProperty":
            q += 8 + psize
        elif ptype == "BoolProperty":
            q += 1
        elif ptype in ("ObjectProperty", "ComponentProperty", "InterfaceProperty"):
            out.append((where + "." + pname, q, struct.unpack_from("<i", data, q)[0]))
            q += psize
        elif ptype == "ArrayProperty":
            count = struct.unpack_from("<i", data, q)[0]
            body, blen = q + 4, psize - 4
            is_struct = False
            if count and blen != 4 * count and blen != 8 * count:
                try:
                    n0 = names[struct.unpack_from("<i", data, body)[0]]
                    t0 = names[struct.unpack_from("<i", data, body + 8)[0]]
                    is_struct = n0 == "None" or t0.endswith("Property")
                except Exception:
                    is_struct = False
            if is_struct:
                r = body
                for k in range(count):
                    r = object_slots(names, data, r, body + blen, f"{where}.{pname}[{k}]", out)
            elif count and blen == 4 * count and (pname in OBJECT_ARRAYS or ARRAY_KINDS.get(pname) == "object"):
                for k in range(count):
                    out.append((f"{where}.{pname}[{k}]", body + 4 * k, struct.unpack_from("<i", data, body + 4 * k)[0]))
            q += psize
        else:
            q += psize
        p = q
    return p


def main(ours_path, src_path, remap, prefixes, everything):
    ours, src = Pkg(ours_path), Pkg(src_path)
    our_paths = {ours.full_path(j + 1): j + 1 for j in range(len(ours.exports))}
    src_paths = {src.full_path(j + 1): j + 1 for j in range(len(src.exports))}

    def remapped(path):
        head, sep, rest = path.partition(".")
        return (remap.get(head, head) + sep + rest) if sep else remap.get(head, head)

    checked = bad = nulled = 0
    for path, j in our_paths.items():
        if not everything and prefixes and not path.startswith(prefixes):
            continue
        i = src_paths.get(path)
        if i is None:
            continue
        e_o, e_s = ours.exports[j - 1], src.exports[i - 1]
        cls = ours.class_of(j)
        if cls.split(".")[-1] != src.class_of(i).split(".")[-1]:
            continue
        head = 8 if is_component_class(cls) else 4
        if e_o[4] != e_s[4]:
            print(f"SIZE  {path}: ours {e_o[4]} B, source {e_s[4]} B (not a verbatim copy)")
            continue
        d_o = ours.t[e_o[5]:e_o[5] + e_o[4]]
        d_s = src.t[e_s[5]:e_s[5] + e_s[4]]
        slots = []
        try:
            object_slots(src.names, d_s, head, len(d_s), path, slots)
        except Exception as ex:
            print(f"WALK  {path}: {ex}")
            continue
        checked += 1
        for where, pos, v_s in slots:
            v_o = struct.unpack_from("<i", d_o, pos)[0]
            want = remapped(src.full_path(v_s)) if v_s else "None"
            got = ours.full_path(v_o) if v_o else "None"
            if v_s and not v_o:
                nulled += 1
                print(f"NULL  {where}: {want} -> None")
            elif want != got:
                bad += 1
                print(f"BAD   {where}: source {want}, ours {got}")
    print(f"{checked} exports checked, {bad} wrong references, {nulled} nulled")
    return 1 if bad else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    remap = {}
    prefixes = ()
    for a in sys.argv[1:]:
        if a.startswith("--remap-imports="):
            remap = dict(x.split("=") for x in a[len("--remap-imports="):].split(","))
        if a.startswith("--prefix="):
            prefixes = tuple(a[len("--prefix="):].split(","))
    sys.exit(main(args[0], args[1], remap, prefixes, "--all" in sys.argv))
