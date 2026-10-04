"""
Set one entry of a MaterialInstanceConstant's VectorParameterValues in place (16 bytes, nothing moves).

    python upk_set_vector_param.py <in.upk> <out.upk> <mic export path> <ParameterName> <r> <g> <b> [<a>]

Written 2026-09-17 for three of Jack's TPS skins (Juicy, Dark Machinations, The Monster) whose head
p_EmissiveColor is negative: TPS's master shader makes a glow of that, BL2's darkens the head.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402


def set_vector(data: bytearray, k: Pkg, i: int, param: str, rgba) -> tuple:
    """Returns the old value; raises when the parameter is not in the block."""
    cls, sup, outer, name, size, off = k.exports[i - 1]
    names = k.names
    q = off + 4
    end = off + size
    while q + 8 <= end:
        n = names[struct.unpack_from("<i", data, q)[0]]
        q += 8
        if n == "None":
            break
        typ = names[struct.unpack_from("<i", data, q)[0]]
        q += 8
        sz, idx = struct.unpack_from("<ii", data, q)
        q += 8
        if typ in ("StructProperty", "ByteProperty"):
            q += 8
        val = q
        if n == "VectorParameterValues" and typ == "ArrayProperty":
            count = struct.unpack_from("<i", data, val)[0]
            p = val + 4
            for _ in range(count):
                # each element: a tagged block (ParameterName, ParameterValue LinearColor, ExpressionGUID) ending in None
                pname = None
                vpos = None
                while True:
                    en = names[struct.unpack_from("<i", data, p)[0]]
                    p += 8
                    if en == "None":
                        break
                    et = names[struct.unpack_from("<i", data, p)[0]]
                    p += 8
                    esz = struct.unpack_from("<i", data, p)[0]
                    p += 8
                    if et in ("StructProperty", "ByteProperty"):
                        p += 8
                    if en == "ParameterName":
                        pname = names[struct.unpack_from("<i", data, p)[0]]
                    elif en == "ParameterValue" and et == "StructProperty":
                        vpos = p
                    p += 1 if et == "BoolProperty" else esz
                if pname == param and vpos is not None:
                    old = struct.unpack_from("<4f", data, vpos)
                    struct.pack_into("<4f", data, vpos, *rgba)
                    return old
            raise LookupError(f"{param} not among the {count} vector parameters")
        q = val + (1 if typ == "BoolProperty" else sz)
    raise LookupError("no VectorParameterValues block")


def main(src, dst, mic, param, values):
    k = Pkg(src)
    data = bytearray(k.t)
    i = k.find(mic, "MaterialInstanceConstant")
    rgba = [float(v) for v in values] + ([1.0] if len(values) == 3 else [])
    old = set_vector(data, k, i, param, rgba)
    open(dst, "wb").write(bytes(data))
    print(f"{mic}: {param} {tuple(round(x, 2) for x in old)} -> {tuple(rgba)}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5:])
