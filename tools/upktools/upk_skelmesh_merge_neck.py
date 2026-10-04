"""
Merge the neck of one head mesh into another as part of its ONE section: the donor triangles whose
vertices sit below --zcut and within --radius of the neck axis are re-encoded in the target's vertex
format, skinned by bone name into the target's chunk, and their UVs are re-mapped onto a plain patch
of the target's own texture (--uv=u0,v0,u1,v1, mirrored cylindrical so no seam), so the mesh keeps
one material slot. The second-section graft (upk_skelmesh_add_neck.py) broke head textures in game.

    python upk_skelmesh_merge_neck.py <ours.upk> <out.upk> <target mesh> <donor.upk> <donor mesh>
                                     [--zcut=152] [--axis=3.2,0] [--radius=8] [--uv=0.151,0.295,0.190,0.328] [--clip=0.4]
                                     [--cap=<xmin>,<ymax>,<zmax>[;...]] [--drop=<x>,<y>,<r>,<zmax>]

Donor vertices that would end up inside the target (above its lowest surface at their x, y) are
pushed down to --clip below that surface, so the neck's top hugs the head's underside (--clip=0
leaves them); --cap holds every donor vertex forward of xmin with |y| <= ymax at or below zmax, first
matching rule wins (an open mouth has no floor, so the throat must stay under the chin's rim: lower at
the mouth's corners, where the jaw is open from z 146 up, than under the chin's centre); --drop
removes the target's own triangles inside a cylinder (the small throat stub Axton's neck was meant to
enter, which would poke out of the new throat).

Written 2026-09-21 for Head Case (Axton's Wedding Day skull) on Jack: the skull ends in a wide bowl
at z 147-153 with a stub to 144 and Jack's body neck ends in a ring at z 144-145 (his own head's
neck ring matches it vertex for vertex), so that neck (r 6.5 around x 3.2, z 144-152, throat sloping
from the chin back to the seam) is copied in. Run upk_compact.py and upk_relayout.py afterwards.
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_mic_merge_parent import top_tags  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_skelmesh_add_neck import BONE, bounds_of, decode, encode_lod, parse_mesh  # noqa: E402


def to_half(f):
    """float -> IEEE half bits (round to nearest; UV range only)."""
    if f == 0:
        return 0
    s = 0
    if f < 0:
        s, f = 0x8000, -f
    e = math.floor(math.log2(f))
    m = f / 2 ** e - 1
    if e < -14:
        return s | int(round(f / 2 ** -24))
    return s | ((e + 15) << 10) | int(round(m * 1024)) & 0x3FF


def lowest_surface(verts, tris, px, py):
    """z of the lowest triangle of the mesh straight above / below (px, py), or None outside it."""
    best = None
    for a, b, c in tris:
        (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = verts[a], verts[b], verts[c]
        det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3)
        if abs(det) < 1e-9:
            continue
        l1 = ((y2 - y3) * (px - x3) + (x3 - x2) * (py - y3)) / det
        l2 = ((y3 - y1) * (px - x3) + (x1 - x3) * (py - y3)) / det
        l3 = 1 - l1 - l2
        if l1 >= -1e-6 and l2 >= -1e-6 and l3 >= -1e-6:
            z = l1 * z1 + l2 * z2 + l3 * z3
            if best is None or z < best:
                best = z
    return best


def parse_args(argv):
    opts = {"zcut": 152.0, "axis": (3.2, 0.0), "radius": 8.0, "uv": (0.151, 0.295, 0.190, 0.328), "clip": 0.4}
    rest = []
    for a in argv:
        if a.startswith("--zcut="):
            opts["zcut"] = float(a[7:])
        elif a.startswith("--clip="):
            opts["clip"] = float(a[7:])
        elif a.startswith("--cap="):
            opts["cap"] = [tuple(float(x) for x in rule.split(",")) for rule in a[6:].split(";")]
        elif a.startswith("--drop="):
            opts["drop"] = tuple(float(x) for x in a[7:].split(","))
        elif a.startswith("--axis="):
            opts["axis"] = tuple(float(x) for x in a[7:].split(","))
        elif a.startswith("--radius="):
            opts["radius"] = float(a[9:])
        elif a.startswith("--uv="):
            opts["uv"] = tuple(float(x) for x in a[5:].split(","))
        else:
            rest.append(a)
    return rest, opts


def main(argv):
    (ours, dst, target, donor_file, donor_mesh), o = parse_args(argv)
    p, d = Package(ours), Package(donor_file)
    pkg = Pkg(ours)
    e, pos, t, hdr, bones, lods, after = parse_mesh(p, target)
    _, _, _, _, dbones, dlods, _ = parse_mesh(d, donor_mesh)
    T, D = lods[0], dlods[0]
    if len(T["chunks"]) != 1 or len(T["sections"]) != 1 or len(D["chunks"]) != 1:
        raise SystemExit("one chunk and one section on each side only")
    cx, cy = o["axis"]
    # ---- the target's own throat stub, dropped (its vertices stay, unreferenced)
    dropped = 0
    if "drop" in o:
        dx, dy, dr, dz = o["drop"]
        tv0 = [decode(b)[2] for b in T["verts"]]
        kept = []
        for k in range(0, len(T["indices"]), 3):
            tr = T["indices"][k:k + 3]
            if all(math.hypot(tv0[v][0] - dx, tv0[v][1] - dy) <= dr and tv0[v][2] <= dz for v in tr):
                dropped += 1
                continue
            kept += tr
        T["indices"] = kept
        T["sections"][0][3] -= dropped
    # ---- donor neck triangles
    keep = set()
    for vi, b in enumerate(D["verts"]):
        _, _, (x, y, z) = decode(b)
        if z <= o["zcut"] and math.hypot(x - cx, y - cy) <= o["radius"]:
            keep.add(vi)
    tris = [D["indices"][k:k + 3] for k in range(0, len(D["indices"]), 3)]
    tris = [tr for tr in tris if all(v in keep for v in tr)]
    used = sorted({v for tr in tris for v in tr})
    if not tris:
        raise SystemExit("no donor triangles selected")
    # ---- clip against the target's underside: nothing of the neck inside the head
    clipped = {}
    if o["clip"] > 0:
        tv = [decode(b)[2] for b in T["verts"]]
        tt = [T["indices"][k:k + 3] for k in range(0, len(T["indices"]), 3)]
        for vi in used:
            x, y, z = decode(D["verts"][vi])[2]
            under = lowest_surface(tv, tt, x, y)
            if under is not None and z > under - o["clip"]:
                clipped[vi] = under - o["clip"]
    if "cap" in o:
        for vi in used:
            x, y, z = decode(D["verts"][vi])[2]
            for xmin, ymax, zmax in o["cap"]:
                if x > xmin and abs(y - cy) <= ymax:
                    if clipped.get(vi, z) > zmax:
                        clipped[vi] = zmax
                    break
    zs = [clipped.get(vi, decode(D["verts"][vi])[2][2]) for vi in used]
    ztop, zbot = max(zs), min(zs)
    # ---- re-encode into the target's chunk: bones by name, UVs onto the patch
    chunk = T["chunks"][0]
    dbm = D["chunks"][0]["bonemap"]
    u0, v0, u1, v1 = o["uv"]
    sets = (T["vsz"] - 28) // 4
    new = []
    maxinfl = chunk["maxinfl"]
    for vi in used:
        b = bytearray(D["verts"][vi])
        bi, bw, (x, y, z) = decode(b)
        if vi in clipped:
            z = clipped[vi]
            struct.pack_into("<f", b, 24, z)
        nbi = [0, 0, 0, 0]
        for k in range(4):
            if bw[k] == 0:
                continue
            name = dbones[dbm[bi[k]]]
            if name not in bones:
                raise SystemExit(f"donor bone {name} is not in the target skeleton")
            ti = bones.index(name)
            if ti not in chunk["bonemap"]:
                chunk["bonemap"].append(ti)
            nbi[k] = chunk["bonemap"].index(ti)
        maxinfl = max(maxinfl, sum(1 for w in bw if w > 0))
        struct.pack_into("<4B", b, 8, *nbi)
        ang = math.atan2(y - cy, x - cx)
        u = u0 + (u1 - u0) * (0.5 + 0.5 * math.sin(ang))          # mirrored: left and right share the patch, no seam
        v = v0 + (v1 - v0) * ((ztop - z) / (ztop - zbot) if ztop > zbot else 0.0)
        uv = struct.pack("<2H", to_half(u), to_half(v))
        new.append(bytes(b[:28]) + uv * sets)
    order = {vi: k for k, vi in enumerate(used)}
    base = len(T["verts"])
    new_indices = [base + order[v] for tr in tris for v in tr]
    if max(new_indices) >= 65536 and T["idx_size"] == 2:
        raise SystemExit("index buffer would need 32-bit indices")
    # ---- grow the one section / chunk (new vertices go after the soft ones, as soft)
    T["sections"][0][3] += len(tris)
    T["indices"] += new_indices
    chunk["soft"] += len(new)
    chunk["maxinfl"] = maxinfl
    for bi_ in chunk["bonemap"]:
        if bi_ not in T["active"]:
            T["active"].append(bi_)
        if bi_ not in T["required"]:
            T["required"].append(bi_)
    T["numverts"] += len(new)
    T["verts"] += new
    # ---- native block: bounds, the rest as it was, LODs re-encoded
    native = bytearray()
    native += bounds_of(T["verts"], bytes(t[:28]))
    native += t[28:hdr["bones_at"] - 4]
    native += t[hdr["bones_at"] - 4:hdr["bones_at"] + BONE * len(bones)]
    native += struct.pack("<ii", hdr["depth"], len(lods))
    raw_fixups = []
    for L in lods:
        start = len(native)
        native += encode_lod(L)
        raw_fixups.append(start + L["raw_hdr_at"])
    native += t[after:]
    # ---- tagged block: ReferencePoseBounds refreshed
    idx = pkg.find(target)
    hdr_len = 8 if is_component_class(pkg.class_of(idx)) else 4
    tags, none_at = top_tags(pkg, pkg.t, e["off"], hdr_len, pos)
    tagged = bytearray(pkg.t[e["off"]:pos])
    for nm, s, en in tags:
        if nm != "ReferencePoseBounds":
            continue
        slots = {}
        q = s + 32
        while True:
            inner = pkg.names[struct.unpack_from("<i", pkg.t, q)[0]]
            if inner == "None":
                break
            typ = pkg.names[struct.unpack_from("<i", pkg.t, q + 8)[0]]
            size = struct.unpack_from("<i", pkg.t, q + 16)[0]
            val = q + 24 + (8 if typ in ("StructProperty", "ByteProperty") else 0)
            slots[inner] = val - e["off"]
            q = val + size
        old = struct.pack("<7f", *struct.unpack_from("<3f", tagged, slots["Origin"]), *struct.unpack_from("<3f", tagged, slots["BoxExtent"]),
                          struct.unpack_from("<f", tagged, slots["SphereRadius"])[0])
        nb = struct.unpack("<7f", bounds_of(T["verts"], old))
        struct.pack_into("<3f", tagged, slots["Origin"], *nb[0:3])
        struct.pack_into("<3f", tagged, slots["BoxExtent"], *nb[3:6])
        struct.pack_into("<f", tagged, slots["SphereRadius"], nb[6])
    blob = bytearray(bytes(tagged) + bytes(native))
    data = bytearray(pkg.t)
    new_off = len(data)
    for at in raw_fixups:                              # bulk offset == its own file position + 16
        struct.pack_into("<I", blob, len(tagged) + at + 12, new_off + len(tagged) + at + 16)
    data += blob
    entry = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, entry + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{target}: +{len(new)} vertices ({len(clipped)} pushed under the head's surface), +{len(tris)} -{dropped} triangles from "
          f"{donor_mesh.split('.')[-1]} (z {zbot:.1f}..{ztop:.1f}, r<={o['radius']} about {o['axis']}), one section of "
          f"{T['sections'][0][3]} triangles, uv patch {o['uv']}; "
          f"export {e['size']} B -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1:])
