"""
Point one object slot of a (AI)BehaviorProviderDefinition's native variable
tail at another object, in place.

    python upk_bpd_tail_set.py <in.upk> <out.upk> <provider path> <variable index> <slot> <object path | None>
    python upk_bpd_tail_set.py <in.upk> <provider path> --list

The tail holds one record per VariableData entry (see upk_fix_bpd_tails.py):
a BVAR_Attribute record is (int, float, object, object, float); slot 0 the
AttributeDefinition, slot 1 the AttributeInitializationDefinition; BVAR_Object
has one object slot. Used 2026-09-13 for Winning, whose shield restore reads
ShieldMaxValue_Player (TPS-only): re-pointed at ShieldMaxValue.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402
import upk_fix_bpd_tails as F  # noqa: E402
from upk_set_tag import resolve_obj  # noqa: E402


def records(pkg, idx):
    """[(variable index, type, [(kind, offset, value)])] for the provider's tail."""
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    q = F.tagged_end(pkg, idx)
    out = []
    for k, t in enumerate(F.var_types(pkg, idx)):
        fields = []
        for kind in F.RECORD[t]:
            fields.append((kind, q, struct.unpack_from("<i" if kind != "f" else "<f", pkg.t, q)[0]))
            q += 4
        out.append((k, t, fields))
    assert q == off + size, f"tail parse ended at {q}, export ends {off + size}"
    return out


def main(argv):
    if "--list" in argv:
        pkg = Pkg(argv[0])
        idx = pkg.find(argv[1])
        for k, t, fields in records(pkg, idx):
            vals = [pkg.obj_path(v) if kind == "o" else (pkg.names[v] if kind == "n" else v) for kind, _, v in fields]
            print(f"  [{k}] {t}: {vals}")
        return
    src, dst, path, var, slot, target = argv[:6]
    pkg = Pkg(src)
    idx = pkg.find(path)
    recs = records(pkg, idx)
    k, t, fields = recs[int(var)]
    obj_fields = [f for f in fields if f[0] == "o"]
    kind, at, old = obj_fields[int(slot)]
    new = resolve_obj(pkg, target)
    data = bytearray(pkg.t)
    struct.pack_into("<i", data, at, new)
    open(dst, "wb").write(bytes(data))
    print(f"{path} var[{var}] {t} slot {slot}: {pkg.obj_path(old)} -> {pkg.obj_path(new)}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1:])
