"""
Remap the FNames UPK Explorer leaves behind inside AnimNodeAimOffset.Profiles.

Usage:  python upk_fix_aimoffset_names.py <source.upk> <imported.upk> <out.upk> <object path prefix>

UPK Explorer rewrites the name indices in tagged-property HEADERS when it
imports an object, but the payload of `Profiles` (array<AimOffsetProfile>) is
a native binary blob it does not understand, and every FName inside it;
ProfileName, 26 BoneNames, 9 AnimNames; keeps its index from the SOURCE
package's name table. BL2 then dies at boot with "Bad name index N/M".

Layout (confirmed against TPS's Quince_Doppel_Streaming_SF.upk):
    int32 count
    per profile:
        FName ProfileName            8
        Vector2D Horizontal/Vertical 16
        int32 AimComponents count    4
        per component: FName BoneName 8 + 9 x AimTransform(28) = 260
        9 x FName AnimName           72

Only patches when every needed name already exists in the target's name
table (true here: the bone names came in with the skeletal mesh, the
Aimoffset_* names with the animset). Prints what it changed.
"""
import struct
import sys

from upk_stale_refs import parse, read_fstring


def load(path):
    buf, imports, exports, ipaths, epaths, eset, cls_of = parse(path)
    pos = 12
    _folder, pos = read_fstring(buf, pos)
    (_flags, name_count, name_off, *_rest) = struct.unpack_from("<IiiiIiI", buf, pos)
    names = []
    p = name_off
    for _ in range(name_count):
        s, p = read_fstring(buf, p)
        p += 8
        names.append(s)
    return bytearray(buf), exports, epaths, cls_of, names


def tags(d, names):
    pos, out = 4, []
    while pos + 8 <= len(d):
        a, _b = struct.unpack_from("<ii", d, pos)
        if names[a] == "None":
            break
        ti, _tn, size, _aidx = struct.unpack_from("<iiii", d, pos + 8)
        t, hdr = names[ti], 24
        if t in ("StructProperty", "ByteProperty"):
            hdr += 8
        if t == "BoolProperty":
            out.append((names[a], t, pos, hdr, 0))
            pos += hdr + 1
            continue
        out.append((names[a], t, pos, hdr, size))
        pos += hdr + size
    return out


def main(src_path, dst_path, out_path, prefix):
    sbuf, sexp, sep, scls, snames = load(src_path)
    dbuf, dexp, dep, dcls, dnames = load(dst_path)
    dindex = {n: i for i, n in enumerate(dnames)}
    patched = 0
    for p in [x for x in dep if x == prefix or x.startswith(prefix + ".")]:
        di = dep.index(p)
        if "AimOffset" not in dcls(dexp[di]["class"]):
            continue
        si = sep.index(p)
        se, de = sexp[si], dexp[di]
        sd = bytes(sbuf[se["off"]: se["off"] + se["size"]])
        dd = bytes(dbuf[de["off"]: de["off"] + de["size"]])
        for (n, t, pos, hdr, size), (_n2, _t2, pos2, hdr2, size2) in zip(tags(sd, snames), tags(dd, dnames)):
            if n != "Profiles":
                continue
            base_s, base_d = pos + hdr, pos2 + hdr2
            (count,) = struct.unpack_from("<i", sd, base_s)
            off = 4
            spots = []
            for _ in range(count):
                spots.append(("ProfileName", off))
                off += 8 + 16
                (ac,) = struct.unpack_from("<i", sd, base_s + off)
                off += 4
                for k in range(ac):
                    spots.append((f"Bone[{k}]", off))
                    off += 8 + 9 * 28
                for k in range(9):
                    spots.append((f"AnimName[{k}]", off))
                    off += 8
            assert off == size, (p, off, size)
            for label, o in spots:
                a, b = struct.unpack_from("<ii", sd, base_s + o)
                want = snames[a]
                if want not in dindex:
                    sys.exit(f"name {want!r} missing from target table; cannot patch by index alone")
                c = dindex[want]
                cur, _ = struct.unpack_from("<ii", dbuf, de["off"] + base_d + o)
                if cur != c:
                    struct.pack_into("<ii", dbuf, de["off"] + base_d + o, c, b)
                    patched += 1
                    print(f"  {p.split('.')[-1]} {label}: {cur} -> {c} ({want})")
    open(out_path, "wb").write(bytes(dbuf))
    print(f"patched {patched} name reference(s) -> {out_path}")


if __name__ == "__main__":
    main(*sys.argv[1:5])
