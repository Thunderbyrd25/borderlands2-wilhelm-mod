"""
Graft the neck of one head mesh onto another as a second section with its own material: the
triangles of the donor whose vertices all carry weight on the Neck bone and sit below --zcut are
re-encoded in the target's vertex format, given their own chunk (bones mapped by name into the
target's skeleton, rigid vertices first), a section, a material slot, and the target's bounds and
per-section LODInfo arrays are extended to match.

    python upk_skelmesh_add_neck.py <ours.upk> <out.upk> <target mesh> <donor.upk> <donor mesh>
                                   <material path> [--zcut=156] [--zfloor=0]

<material path> must already be an export or import of ours (upk_add_import.py). Cooked BL2/TPS
LOD layout (2026-09-16): Sections{u16 material, u16 chunk, u32 base index, u32 tris, u8 sort};
FMultiSizeIndexContainer{u32 cpu, u8 size, then count+elements}; ActiveBoneIndices u16[];
Chunks{u32 base vertex, empty rigid/soft arrays, BoneMap u16[], i32 rigid, i32 soft, i32 max
influences}; u32 size; u32 vertices; RequiredBones u8[]; RawPointIndices bulk; vertex buffer
{4 x u32 header, extension, origin, elem size, count, data}; one trailing int. Vertex: TangentX,
TangentZ, bones[4], weights[4], position, UVs (half2 per set; 32 B with one set, 40 B with three).
Written for the Vault Hunter heads re-used on Jack (Axton's body carries his neck; Jack's heads
carry theirs): O'-Lantern, Crustacean, Head of Hyperion showed a collar gap.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_mic_merge_parent import elements, tag_end, top_tags  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402

BONE = 52


def half(h):
    s = (h >> 15) & 1
    e = (h >> 10) & 0x1F
    m = h & 0x3FF
    v = m / 1024.0 * 2 ** -14 if e == 0 else (1 + m / 1024.0) * 2 ** (e - 15)
    return -v if s else v


def parse_mesh(p, mesh):
    """(export entry, native block offset in file, native bytes, header fields, bones, LODs, offset after LODs)."""
    e, pos, t = trailer(p, mesh)
    nmat = struct.unpack_from("<i", t, 28)[0]
    mats = list(struct.unpack_from(f"<{nmat}i", t, 32))
    q = 32 + 4 * nmat
    origin_rot = bytes(t[q:q + 24])
    q += 24
    nb = struct.unpack_from("<i", t, q)[0]
    q += 4
    bones_at = q
    bones = []
    for k in range(nb):
        ni, nn = struct.unpack_from("<ii", t, q)
        bones.append(p.name(ni) + (f"_{nn - 1}" if nn else ""))
        q += BONE
    depth = struct.unpack_from("<i", t, q)[0]
    q += 4
    nlod = struct.unpack_from("<i", t, q)[0]
    q += 4
    lods = []
    for _ in range(nlod):
        L = {}
        ns = struct.unpack_from("<i", t, q)[0]
        q += 4
        L["sections"] = [list(struct.unpack_from("<HHIIB", t, q + 13 * k)) for k in range(ns)]
        q += 13 * ns
        L["idx_hdr"] = struct.unpack_from("<IB", t, q)
        q += 5
        esz, cnt = struct.unpack_from("<ii", t, q)
        q += 8
        L["idx_size"] = esz
        L["indices"] = list(struct.unpack_from(f"<{cnt}H" if esz == 2 else f"<{cnt}I", t, q))
        q += esz * cnt
        nab = struct.unpack_from("<i", t, q)[0]
        q += 4
        L["active"] = list(struct.unpack_from(f"<{nab}H", t, q))
        q += 2 * nab
        nch = struct.unpack_from("<i", t, q)[0]
        q += 4
        L["chunks"] = []
        for _c in range(nch):
            base = struct.unpack_from("<I", t, q)[0]
            q += 4
            if struct.unpack_from("<ii", t, q) != (0, 0):
                raise SystemExit("chunk with CPU vertex arrays: not a cooked mesh")
            q += 8
            nbm = struct.unpack_from("<i", t, q)[0]
            q += 4
            bm = list(struct.unpack_from(f"<{nbm}H", t, q))
            q += 2 * nbm
            nr, nsv, mbi = struct.unpack_from("<iii", t, q)
            q += 12
            L["chunks"].append({"base": base, "bonemap": bm, "rigid": nr, "soft": nsv, "maxinfl": mbi})
        L["size"], L["numverts"] = struct.unpack_from("<II", t, q)
        q += 8
        nreq = struct.unpack_from("<i", t, q)[0]
        q += 4
        L["required"] = list(t[q:q + nreq])
        q += nreq
        L["raw_hdr"] = list(struct.unpack_from("<IiiI", t, q))
        q += 16
        L["raw"] = bytes(t[q:q + L["raw_hdr"][2]])
        q += L["raw_hdr"][2]
        L["vb_hdr"] = bytes(t[q:q + 40])
        q += 40
        vsz, vcnt = struct.unpack_from("<ii", t, q)
        q += 8
        L["vsz"] = vsz
        L["verts"] = [bytes(t[q + v * vsz:q + (v + 1) * vsz]) for v in range(vcnt)]
        q += vsz * vcnt
        L["tail"] = bytes(t[q:q + 4])
        q += 4
        lods.append(L)
    return e, pos, t, {"nmat": nmat, "mats": mats, "origin_rot": origin_rot, "bones_at": bones_at, "depth": depth}, bones, lods, q


def decode(b):
    bi = struct.unpack_from("<4B", b, 8)
    bw = struct.unpack_from("<4B", b, 12)
    pos = struct.unpack_from("<fff", b, 16)
    return bi, bw, pos


def encode_lod(L):
    out = bytearray()
    out += struct.pack("<i", len(L["sections"]))
    for s in L["sections"]:
        out += struct.pack("<HHIIB", *s)
    out += struct.pack("<IB", *L["idx_hdr"])
    fmt = "H" if L["idx_size"] == 2 else "I"
    out += struct.pack("<ii", L["idx_size"], len(L["indices"])) + struct.pack(f"<{len(L['indices'])}{fmt}", *L["indices"])
    out += struct.pack("<i", len(L["active"])) + struct.pack(f"<{len(L['active'])}H", *L["active"])
    out += struct.pack("<i", len(L["chunks"]))
    for c in L["chunks"]:
        out += struct.pack("<Iii", c["base"], 0, 0) + struct.pack("<i", len(c["bonemap"])) + struct.pack(f"<{len(c['bonemap'])}H", *c["bonemap"])
        out += struct.pack("<iii", c["rigid"], c["soft"], c["maxinfl"])
    out += struct.pack("<II", L["size"], L["numverts"])
    out += struct.pack("<i", len(L["required"])) + bytes(L["required"])
    L["raw_hdr_at"] = len(out)                      # the bulk header's offset field is rebased by the caller
    out += struct.pack("<IiiI", *L["raw_hdr"]) + L["raw"]
    out += L["vb_hdr"] + struct.pack("<ii", L["vsz"], len(L["verts"])) + b"".join(L["verts"])
    out += L["tail"]
    return bytes(out)


def bounds_of(verts, old=None):
    """FBoxSphereBounds covering the vertices and, when given, the mesh's previous bounds (the cooked
    radius is padded beyond the box; keep at least that)."""
    xs = [struct.unpack_from("<fff", b, 16) for b in verts]
    lo = [min(v[i] for v in xs) for i in range(3)]
    hi = [max(v[i] for v in xs) for i in range(3)]
    if old is not None:
        o = struct.unpack("<7f", old)
        lo = [min(lo[i], o[i] - o[3 + i]) for i in range(3)]
        hi = [max(hi[i], o[i] + o[3 + i]) for i in range(3)]
    origin = [(lo[i] + hi[i]) / 2 for i in range(3)]
    extent = [(hi[i] - lo[i]) / 2 for i in range(3)]
    radius = max(sum((v[i] - origin[i]) ** 2 for i in range(3)) for v in xs) ** 0.5
    if old is not None:
        radius = max(radius, o[6])
    return struct.pack("<7f", *origin, *extent, radius)


def extend_lodinfo(pkg, t, off, hdr, end, extra_sections):
    """The tagged block with LODInfo[0].bEnableShadowCasting / TriangleSortSettings grown by
    `extra_sections` entries (element 0 repeated); returns (new tagged bytes, bounds tag payload offset)."""
    tags, none_at = top_tags(pkg, t, off, hdr, end)
    out = bytearray(t[off:off + hdr])
    bounds_off = None
    for nm, s, e in tags:
        if nm == "ReferencePoseBounds":
            bounds_off = len(out) + 32           # 24 tag bytes + 8 struct-type name -> the 7 floats
        if nm != "LODInfo":
            out += t[s:e]
            continue
        lod_elems = elements(pkg, t, s, e)
        new_elems = []
        for pn, body in lod_elems:
            # body: tags ... None(8); rewrite the two per-section arrays inside
            q = 0
            nb = bytearray()
            while True:
                n = pkg.names[struct.unpack_from("<i", body, q)[0]]
                if n == "None":
                    nb += body[q:q + 8]
                    break
                q2 = tag_end(pkg, body, q)
                typ = pkg.names[struct.unpack_from("<i", body, q + 8)[0]]
                if n == "bEnableShadowCasting" and typ == "ArrayProperty":
                    cnt = struct.unpack_from("<i", body, q + 24)[0]
                    vals = bytes(body[q + 28:q + 28 + cnt])
                    vals += vals[:1] * extra_sections
                    payload = struct.pack("<i", len(vals)) + vals
                    nb += body[q:q + 16] + struct.pack("<ii", len(payload), 0) + payload
                elif n == "TriangleSortSettings" and typ == "ArrayProperty":
                    el = elements(pkg, body, q, q2)
                    el = el + [el[0]] * extra_sections
                    payload = struct.pack("<i", len(el)) + b"".join(b for _, b in el)
                    nb += body[q:q + 16] + struct.pack("<ii", len(payload), 0) + payload
                else:
                    nb += body[q:q2]
                q = q2
            new_elems.append(bytes(nb))
        payload = struct.pack("<i", len(new_elems)) + b"".join(new_elems)
        out += t[s:s + 16] + struct.pack("<ii", len(payload), 0) + payload
    out += t[none_at:none_at + 8]
    return bytes(out), bounds_off


def main(argv):
    ours, dst, target, donor_file, donor_mesh, material = argv[:6]
    zcut = 156.0
    zfloor = 0.0
    for a in argv[6:]:
        if a.startswith("--zcut="):
            zcut = float(a[7:])
        elif a.startswith("--zfloor="):
            zfloor = float(a[9:])
    p, d = Package(ours), Package(donor_file)
    pkg = Pkg(ours)
    e, pos, t, hdr, bones, lods, after = parse_mesh(p, target)
    _, _, dt, dhdr, dbones, dlods, _ = parse_mesh(d, donor_mesh)
    mpath = material.split("|")[0]
    mat_idx = None
    j = p.find_export(mpath)
    if j is not None:
        mat_idx = j + 1
    else:
        for i in range(len(p.imports)):
            if p.obj_path(-i - 1) == mpath:
                mat_idx = -i - 1
                break
    if mat_idx is None:
        raise SystemExit(f"{material}: not an export or import of {ours}")
    T, D = lods[0], dlods[0]
    tbone = {n: i for i, n in enumerate(bones)}
    # ---- donor neck vertices and triangles
    dchunk_bm = D["chunks"][0]["bonemap"] if len(D["chunks"]) == 1 else None
    if dchunk_bm is None:
        raise SystemExit("donor with several chunks: not handled")
    neck_bone = dchunk_bm.index(dbones.index("Neck")) if dbones.index("Neck") in dchunk_bm else None
    keep = set()
    for vi, b in enumerate(D["verts"]):
        bi, bw, posn = decode(b)
        if any(bw[k] > 0 and bi[k] == neck_bone for k in range(4)) and zfloor <= posn[2] <= zcut:
            keep.add(vi)
    tris = [D["indices"][k:k + 3] for k in range(0, len(D["indices"]), 3)]
    tris = [tr for tr in tris if all(v in keep for v in tr)]
    used = sorted({v for tr in tris for v in tr})
    if not tris:
        raise SystemExit("no donor triangles selected")
    # ---- re-encode: bones by name into the target skeleton, rigid first, target vertex size
    new_bm = []
    verts = []
    for vi in used:
        b = bytearray(D["verts"][vi])
        bi, bw, posn = decode(b)
        nbi = [0, 0, 0, 0]
        for k in range(4):
            if bw[k] == 0:
                continue
            name = dbones[dchunk_bm[bi[k]]]
            if name not in tbone:
                raise SystemExit(f"donor bone {name} is not in the target skeleton")
            ti = tbone[name]
            if ti not in new_bm:
                new_bm.append(ti)
            nbi[k] = new_bm.index(ti)
        struct.pack_into("<4B", b, 8, *nbi)
        uv0 = bytes(b[28:32])
        sets = (T["vsz"] - 28) // 4
        nb = bytes(b[:28]) + uv0 * sets
        verts.append((vi, sum(1 for w in bw if w > 0) == 1, nb))
    verts.sort(key=lambda x: (not x[1], x[0]))          # rigid (single-bone) first, stable
    order = {vi: k for k, (vi, _, _) in enumerate(verts)}
    base_vertex = len(T["verts"])
    nrigid = sum(1 for _, rigid, _ in verts if rigid)
    maxinfl = max(sum(1 for w in decode(D["verts"][vi])[1] if w > 0) for vi in used)
    new_indices = [base_vertex + order[v] for tr in tris for v in tr]
    if max(new_indices) >= 65536 and T["idx_size"] == 2:
        raise SystemExit("index buffer would need 32-bit indices")
    # ---- assemble the LOD
    T["sections"].append([hdr["nmat"], len(T["chunks"]), len(T["indices"]), len(tris), 0])
    T["indices"] += new_indices
    T["chunks"].append({"base": base_vertex, "bonemap": new_bm, "rigid": nrigid, "soft": len(verts) - nrigid, "maxinfl": maxinfl})
    for bi_ in new_bm:
        if bi_ not in T["active"]:
            T["active"].append(bi_)
    T["numverts"] += len(verts)
    T["verts"] += [nb for _, _, nb in verts]
    # ---- native block: bounds, materials (+1), origin/rot, skeleton, depth, LODs, trailing, NameIndexMap
    native = bytearray()
    native += bounds_of(T["verts"], bytes(t[:28]))
    native += struct.pack("<i", hdr["nmat"] + 1) + struct.pack(f"<{hdr['nmat'] + 1}i", *(hdr["mats"] + [mat_idx]))
    native += hdr["origin_rot"]
    native += t[hdr["bones_at"] - 4:hdr["bones_at"] + BONE * len(bones)]
    native += struct.pack("<ii", hdr["depth"], len(lods))
    raw_fixups = []
    for L in lods:
        start = len(native)
        native += encode_lod(L)
        raw_fixups.append(start + L["raw_hdr_at"])
    native += t[after:]
    # ---- tagged block with the per-section arrays grown, bounds tag refreshed
    hdr_len = 8 if is_component_class(pkg.class_of(pkg.find(target))) else 4
    tagged, bounds_off = extend_lodinfo(pkg, pkg.t, e["off"], hdr_len, pos, 1)
    tagged = bytearray(tagged)
    if bounds_off is not None:
        # a tagged BoxSphereBounds (the tight reference-pose one, unlike the padded native Bounds):
        # Origin / BoxExtent (Vector structs) and SphereRadius (float) as nested tags
        slots = {}
        q = bounds_off
        while True:
            n = pkg.names[struct.unpack_from("<i", tagged, q)[0]]
            if n == "None":
                break
            typ = pkg.names[struct.unpack_from("<i", tagged, q + 8)[0]]
            size = struct.unpack_from("<i", tagged, q + 16)[0]
            val = q + 24 + (8 if typ in ("StructProperty", "ByteProperty") else 0)
            slots[n] = val
            q = val + size
        old = struct.pack("<7f", *struct.unpack_from("<3f", tagged, slots["Origin"]), *struct.unpack_from("<3f", tagged, slots["BoxExtent"]),
                          struct.unpack_from("<f", tagged, slots["SphereRadius"])[0])
        bounds = struct.unpack("<7f", bounds_of(T["verts"], old))
        struct.pack_into("<3f", tagged, slots["Origin"], *bounds[0:3])
        struct.pack_into("<3f", tagged, slots["BoxExtent"], *bounds[3:6])
        struct.pack_into("<f", tagged, slots["SphereRadius"], bounds[6])
    blob = bytearray(bytes(tagged) + bytes(native))
    data = bytearray(pkg.t)
    new_off = len(data)
    for at in raw_fixups:                              # bulk offset == its own file position + 16
        struct.pack_into("<I", blob, len(tagged) + at + 12, new_off + len(tagged) + at + 16)
    data += blob
    idx = pkg.find(target)
    entry = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, entry + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{target}: +{len(verts)} vertices ({nrigid} rigid), +{len(tris)} triangles from {donor_mesh.split('.')[-1]} below z={zcut}, "
          f"bones {[bones[i] for i in new_bm]}, material slot {hdr['nmat']} -> {material.split('|')[0].split('.')[-1]}; export {e['size']} B -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1:])
