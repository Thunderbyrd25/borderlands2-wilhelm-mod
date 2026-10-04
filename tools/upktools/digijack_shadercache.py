"""
Build a BL2-format SeekFreeShaderCache for the Digi-Jack materials and append
it to the Doppelganger streaming package.

What goes in:
  * BL2's own compiled shaders for Master_Player (Jack's body permutation,
    RefShaderCache material map: sw_EnableHologram 0, sw_AsassinHead 0,
    p_Normal TC_Normalmap), with every masked pixel shader patched by
    digijack_shaderpatch.py (holes + glow) and given a new GUID. Vertex
    shaders and the rest are referenced by their RefShaderCache GUIDs.
  * One material shader map per Digi-Jack material object that lives in the
    streaming file: the imported TPS M_DigiJack_Master (no static params) and
    its MI_DigiJack_Body / MI_DigiJack_Head static permutations (static sets
    copied byte-for-byte from the MIC exports), each with a uniform
    expression set laid out for the patched code (see SLOT MAP below).

The engine resolves a material's shader map by (BaseMaterialId, static
parameters); those objects carry TPS's own Ids, so nothing collides with the
global cache, and Jack's normal Master_Player materials are untouched.

Usage:
  python digijack_shadercache.py <streaming.upk> <out.upk>
Re-run after every UPK Explorer save of the streaming file (the blob holds
absolute file offsets; the tool detects and replaces an existing cache).
"""
import os
import pickle
import struct
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package, CACHE_EXPORT_NAME, _generations_pos  # noqa: E402
from d3d9shader import disassemble, assemble, shader_code  # noqa: E402
from digijack_shaderpatch import patch_basepass, patch_mask_only  # noqa: E402
import inspire_shaders  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DECOMP = os.path.join(HERE, "..", "..", "extracted-assets", "decompressed")
REF_CACHE = os.path.join(DECOMP, "RefShaderCache-PC-D3D-SM3.upk")
JACK_MAP_INDEX = 12908          # RefShaderCache material map for Jack's body permutation
MATERIALS = ("M_DigiJack_Master", "MI_DigiJack_Body", "MI_DigiJack_Head", "MI_DigiJack_WristLasers")
MASTER_ID = bytes.fromhex("ca03ad8c54266a4a802dade910dfe5c0")   # TPS M_DigiJack_Master resource Id

# Compound Interest's floating "$ 000170" (2026-09-14): BL2 draws its damage numbers with
# FX_CHAR_Damage_Matrix's Mat_Number_SixDigit / Mat_Number_K particle materials (TPS's number
# effect is a copy of that particle). Mat_Number_K's pixel shader places its glyph in a 7-cell
# strip at u' = 7u - 4 - 0.4*(digits-1), i.e. right after the last digit of the centred number.
# The glyph materials below are byte-copies of Mat_Number_K (upk_copy_exports, trailer re-Id'd
# by the build script) whose base-pass pixel shaders get those two constants changed so the
# glyph sits LEFT of the first digit ("$", one cell out) or, for the coin the number sits on,
# in the middle cell of TPS's 840x120 coin sprite with no per-digit shift at all.
GLYPH_REF_MAP = 7369                 # RefShaderCache map of Mat_Number_K
GLYPH_TYPE = "TBasePassPixelShaderFNoLightMapPolicySkyLight"
GLYPHS = {                           # material export name -> (resource Id, cell offset, per-digit shift)
    "Mat_Number_Dollar": (bytes.fromhex("d0774a5e1c2b4c8e9f3a6b1e5c0d2f81"), -2.0, 0.4),
    "Mat_Number_Coin": (bytes.fromhex("6e1b93c2a4f04d0b8c57e2d1b09a3f44"), -3.0, 0.0),
}


def patch_glyph(txt, offset, shift):
    """Mat_Number_K base pass: c0.w is the per-digit shift (-0.4), c1.y the cell offset (-4)."""
    import re
    lines = txt.splitlines()
    hit = 0
    for i, l in enumerate(lines):
        m = re.match(r"\s*def (c[01]), (.*)", l)
        if not m:
            continue
        vals = [v.strip() for v in m.group(2).split(",")]
        if m.group(1) == "c0" and vals[3].startswith("-0.4"):
            vals[3] = repr(float(shift)); hit += 1
        elif m.group(1) == "c1" and vals[1] == "-4":
            vals[1] = repr(float(offset)); hit += 1
        lines[i] = f"    def {m.group(1)}, " + ", ".join(vals)
    assert hit == 2, f"glyph constants not found ({hit})"
    return "\n".join(lines) + "\n"


def glyph_bodies(ref, D, index, gmap, allowed, name_of, offset, shift):
    """{(vf, type): (guid, parts, patched)} for a glyph material's map: the base-pass pixel
    shaders (one per vertex-factory family) get the mirrored constants and fresh GUIDs."""
    out, done = {}, {}
    for vf, ents in gmap.items():
        for t, g in ents:
            if t != GLYPH_TYPE:
                out[(vf, t)] = (g, None, False)
                continue
            if g not in done:
                typ, s, e = index[g]
                body = D[s:e]
                code, tail = shader_code(body)
                new_code = assemble(patch_glyph(disassemble(code), offset, shift))
                new_guid = uuid.uuid4().bytes
                assert tail[12:28] == g
                new_tail, hits = remap_tail_names(tail[:12] + new_guid + tail[28:], ref, allowed, name_of)
                ref_base = ref.exports[0]["off"]
                done[g] = (new_guid, (body[:2], new_code, new_tail, ref_base + s + 6 + len(code), ref_base + e), True)
            out[(vf, t)] = done[g]
    return out


# ---------------------------------------------------------------- uniform expressions
# SLOT MAP (must agree with digijack_shaderpatch.py):
#   vectors 0..21 -> UniformPixelVector_N; scalars 0..19 -> UniformPixelScalars_(N/4).(xyzw)
#   2D textures 0..6 -> PixelUE_Texture2D_N; Tex#k indexes the MIC's texture list:
#   [0 StubFlat_Nrm, 1 GrainyScanLines, 2 StubBlack_Gray, 3 Fire_Tile_Dif, 4 StubGray_Gray,
#    5 FastTravel_Enter_LUT, 6.. the MIC's own p_Normal/p_Masks/p_Diffuse]
def Const(r, g=0.0, b=0.0, a=0.0, vt=15):
    return ("Constant", (r, g, b, a), vt)


def Vec(name, default):
    return ("VectorParameter", name, default)


def Scalar(name, default):
    return ("ScalarParameter", name, default)


def Tex(i):
    return ("Texture", i)


def TexParam(name, i):
    return ("TextureParameter", name, i)


TIME = ("Time",)


def Mul(a, b):
    return ("FoldedMath", a, b, 2)


def Periodic(x):
    return ("Periodic", x)


def Frac(x):
    return ("Frac", x)


def Abs(x):
    return ("Abs", x)


def Sin(x):
    return ("Sine", x, 0)


def Append(a, b, n=1):
    return ("AppendVector", a, b, n)


def Panner(sx, sy):
    return Append(Periodic(Mul(TIME, Const(sx))), Periodic(Mul(TIME, Const(sy))), 1)


ONE4 = (1.0, 1.0, 1.0, 1.0)
UNIFORM_VECTORS = [
    Vec("SelectionColor", (0, 0, 0, 1)),                    # 0
    Vec("p_EmissiveColor", (0.0231743, 9.04732, 1.30935, 1)),
    Vec("p_PowerEmissiveColor", (0, 14.5545, 20, 0)),
    Panner(0.003334, -0.033333),                            # 3  fire noise scroll
    Vec("DigiJack_Color", (0.2, 1, 3, 1)),                  # 4  digistruct + glow colour
    Vec("p_AColorMidtone", ONE4), Vec("p_AColorHilight", ONE4), Vec("p_AColorShadow", ONE4),
    Vec("p_BColorMidtone", ONE4), Vec("p_BColorHilight", ONE4), Vec("p_BColorShadow", ONE4),
    Vec("p_CColorMidtone", ONE4), Vec("p_CColorHilight", ONE4), Vec("p_CColorShadow", ONE4),
    Vec("p_PatternColor", ONE4),                            # 14 (layer deleted)
    Const(0, 0, 0, 0, 8), Const(0, 0, 0, 0, 8),             # 15,16 (were pattern rotation trig)
    Panner(0.0, -0.1),                                      # 17 scanline scroll 1
    Panner(0.0, -0.05),                                     # 18 scanline scroll 2
    Vec("p_DecalColor", ONE4), Const(0, 0, 0, 0, 8), Const(0, 0, 0, 0, 8),   # 19..21 (layer deleted)
]
_E = Scalar("p_DigiStructEnable", 0.0)
UNIFORM_SCALARS = [
    TIME,                                                   # 0
    Mul(TIME, Const(0.003334)), Mul(TIME, Const(-0.033333)),
    Periodic(Mul(TIME, Const(-0.033333))), Periodic(Mul(TIME, Const(0.003334))),
    Scalar("p_EnablePowerEmissive", 0.0),                   # 5
    _E,                                                     # 6
    Mul(_E, Const(-0.2)),                                   # 7
    Frac(Mul(_E, Const(-0.2))),                             # 8  digistruct sweep
    Scalar("p_DigistructToggle", 0.0),                      # 9
    Scalar("p_HoleScale", 40.0),                            # 10 (was p_ColorStructEnable)
    Periodic(Mul(TIME, Const(0.05))),                       # 11 hole scroll (was highlights)
    Scalar("p_ShadowsIntensity", 2.0),                      # 12
    Scalar("p_HighlightsIntensity", 2.0),                   # 13 (moved here)
    Abs(Sin(Mul(TIME, Const(8.30476)))),                    # 14
    Abs(Sin(Mul(TIME, Const(17.7209)))),                    # 15
    TIME,                                                   # 16
    Const(0.0), Const(0.0),                                 # 17, 18
    Scalar("p_GlowIntensity", 1.0),                         # 19
]
UNIFORM_TEX2D = [
    TexParam("p_Normal", 0), TexParam("p_Masks", 2), Tex(3), TexParam("p_Diffuse", 4),
    Tex(5), Tex(1), TexParam("p_Decal", 4),
]


class Writer:
    def __init__(self, name_of):
        self.name_of = name_of    # str -> index in the target name table
        self.buf = bytearray()

    def fname(self, s):
        self.buf += struct.pack("<ii", self.name_of(s), 0)

    def i32(self, v):
        self.buf += struct.pack("<i", v)

    def raw(self, b):
        self.buf += b

    def fstring(self, s):
        enc = s.encode("ascii") + b"\0"
        self.buf += struct.pack("<i", len(enc)) + enc

    def expr(self, e):
        k = e[0]
        self.fname("FMaterialUniformExpression" + k)
        if k == "Constant":
            self.buf += struct.pack("<4f", *e[1]) + bytes([e[2]])
        elif k == "VectorParameter":
            self.fname(e[1]); self.buf += struct.pack("<4f", *e[2])
        elif k == "ScalarParameter":
            self.fname(e[1]); self.buf += struct.pack("<f", e[2])
        elif k == "Texture":
            self.i32(e[1])
        elif k == "TextureParameter":
            self.fname(e[1]); self.i32(e[2])
        elif k == "Time":
            pass
        elif k == "Sine":
            self.expr(e[1]); self.i32(e[2])
        elif k in ("Periodic", "Frac", "Abs"):
            self.expr(e[1])
        elif k == "FoldedMath":
            self.expr(e[1]); self.expr(e[2]); self.buf += bytes([e[3]])
        elif k == "AppendVector":
            self.expr(e[1]); self.expr(e[2]); self.i32(e[3])
        else:
            raise ValueError(k)


# ---------------------------------------------------------------- source data
def load_ref():
    ref = Package(REF_CACHE)
    ex = ref.exports[0]
    D = bytes(ref.buf[ex["off"]:ex["off"] + ex["size"]])
    base = ex["off"]

    def fname(at):
        a, b = struct.unpack_from("<ii", D, at)
        return ref.name(a), at + 8
    p = 4
    _, p = fname(p)
    p += 4 + 1
    n, = struct.unpack_from("<i", D, p); p += 4
    type_crcs = []
    for _ in range(n):
        nm, p = fname(p); crc, = struct.unpack_from("<I", D, p); p += 4
        type_crcs.append((nm, crc))
    index = pickle.load(open(os.path.join(DECOMP, "bl2_cache_shader_index.pkl"), "rb"))
    maps = pickle.load(open(os.path.join(DECOMP, "bl2_cache_maps.pkl"), "rb"))
    # VF CRC map sits right after the shader section
    end_of_shaders = max(e for _, _, e in index.values())
    p = end_of_shaders
    n, = struct.unpack_from("<i", D, p); p += 4
    vf_crcs = []
    for _ in range(n):
        nm, p = fname(p); crc, = struct.unpack_from("<I", D, p); p += 4
        vf_crcs.append((nm, crc))
    jack = pickle.load(open(os.path.join(DECOMP, "jack_map_12908.pkl"), "rb"))
    s, e_, bid, statics, body = maps[JACK_MAP_INDEX]
    ver, lic, extra = struct.unpack_from("<iii", D, body - 16)
    from shadercache_maps import decode_map_body
    s, e_, bid, statics, body = maps[GLYPH_REF_MAP]
    global GLYPH_MAP
    GLYPH_MAP = decode_map_body(ref, D[body:e_])["mesh"]
    return ref, D, index, type_crcs, vf_crcs, jack, (ver, lic, extra)


GLYPH_MAP = None


def remap_tail_names(tail, ref, allowed, name_of):
    """The FShader tail carries FNames from the Ref cache's name table (the
    vertex-factory parameter class or None at +0, the shader type at +28, the
    vertex factory for mesh shaders at +40/+46). Rewrite every (idx, 0) pair
    whose Ref name is one the cache is known to use into the target table."""
    out = bytearray(tail)
    hits = []
    p = 0
    while p + 8 <= len(tail):
        a, b = struct.unpack_from("<ii", tail, p)
        if b == 0 and 0 <= a < len(ref.names) and ref.name(a) in allowed:
            struct.pack_into("<ii", out, p, name_of(ref.name(a)), 0)
            hits.append((p, ref.name(a)))
            p += 8
            continue
        p += 2
    return bytes(out), hits


def patched_bodies(ref, D, index, jack, allowed, name_of):
    """{(vf, type): (guid, body)} for every shader of Jack's map; masked pixel
    shaders get patched code + a fresh GUID, everything else keeps its Ref GUID."""
    out = {}
    for vf, ents in jack.items():
        for t, g in ents:
            typ, s, e = index[g]
            body = D[s:e]
            code, tail = shader_code(body)
            is_ps = struct.unpack_from("<I", code)[0] == 0xffff0300
            txt = disassemble(code) if is_ps else ""
            if is_ps and "texkill" in txt and "UniformPixelScalars_2" in txt:
                fn = patch_basepass if t.startswith("TBasePassPixelShader") else patch_mask_only
                new_code = code if BISECT.endswith("orig") else assemble(fn(txt))
                new_guid = uuid.uuid4().bytes
                assert tail[12:28] == g, "shader Id not at tail+12"
                new_tail = tail[:12] + new_guid + tail[28:]
                new_tail, hits = remap_tail_names(new_tail, ref, allowed, name_of)
                names = [n for _, n in hits]
                assert t in names and "None" in names, f"{vf}/{t}: tail names {hits}"
                ref_base = ref.exports[0]["off"]
                old_tail_start = ref_base + s + 6 + len(code)      # file offset of the tail in the Ref cache
                old_end = ref_base + e
                out[(vf, t)] = (new_guid, (body[:2], new_code, new_tail, old_tail_start, old_end), True)
            else:
                out[(vf, t)] = (g, None, False)
    return out


def finish_body(parts, body_file_off):
    """Assemble a shader body for its final position. Mesh-material shaders
    carry an ABSOLUTE FILE OFFSET in their tail (the vertex-factory parameter
    block's skip offset: tail+72 in pixel shaders, +68/+74 in vertex shaders,
    pointing just past that block); it has to be rebased or the loader seeks
    into nowhere ("Ran out of virtual memory" at the main menu)."""
    head, code, tail, old_tail_start, old_end = parts
    new_tail_start = body_file_off + 6 + len(code)
    out = bytearray(tail)
    n = 0
    p = 0
    while p + 4 <= len(tail):
        v, = struct.unpack_from("<I", tail, p)
        if old_tail_start <= v <= old_end:
            struct.pack_into("<I", out, p, new_tail_start + (v - old_tail_start))
            n += 1
            p += 4
            continue
        p += 2
    assert n <= 1, f"unexpected offset count {n} in tail"
    return head + struct.pack("<i", len(code)) + code + bytes(out), n


def static_set_bytes(pkg, export_index):
    """The FStaticParameterSet at the end of a material (instance) export."""
    e = pkg.exports[export_index]
    if pkg.obj_path(e["class"]) == "Engine.Material":
        return MASTER_ID + bytes(16)          # the master itself: Id + four empty arrays
    d = bytes(pkg.buf[e["off"]:e["off"] + e["size"]])
    k = d.rfind(MASTER_ID)
    assert k >= 0, f"no BaseMaterialId in {pkg.obj_path(export_index + 1)}"
    q = k + 16
    for extra in (24, 36, 21, 24):
        c, = struct.unpack_from("<i", d, q); q += 4
        q += c * (8 + extra)
    assert q == len(d), f"static set does not end the export ({q} vs {len(d)})"
    return d[k:q]


# ---------------------------------------------------------------- blob
BISECT = os.environ.get("DIGIJACK_BISECT", "")   # "noshaders" / "nomaps" for load-crash bisection


def build_blob(dst: Package, blob_file_offset: int):
    ref, D, index, type_crcs, vf_crcs, jack, (ver, lic, extra) = load_ref()
    allowed = {"None"} | {nm for nm, _ in type_crcs} | {nm for nm, _ in vf_crcs} | {
        s for s, _ in ref.names if s.endswith("VertexFactoryShaderParameters")}
    shaders = patched_bodies(ref, D, index, jack, allowed, dst.ensure_name)
    glyph_targets = []                 # (export index, name) for glyph materials present in the package
    for i, e in enumerate(dst.exports):
        if e["name"] in GLYPHS:
            glyph_targets.append((i, e["name"]))
    glyph_shaders = {}
    for _, gname in glyph_targets:
        _, off, sh = GLYPHS[gname]
        glyph_shaders[gname] = glyph_bodies(ref, D, index, GLYPH_MAP, allowed, dst.ensure_name, off, sh)
    # the Inspire materials: Borderlands 2 maps with the Pre-Sequel's base pass pixel shader
    inspire_targets = [(i, e["name"]) for i, e in enumerate(dst.exports)
                       if e["name"] in inspire_shaders.PORT
                       and dst.obj_path(i + 1).startswith("Quince_FX.Materials.")]
    inspire_bodies = {}
    if inspire_targets:
        inspire_bodies = inspire_shaders.new_bodies(ref, D, index, allowed, dst.ensure_name,
                                                    remap_tail_names, shader_code)
        print(f"Inspire: {len(inspire_targets)} material(s) present, {len(inspire_bodies)} pixel shader(s) rebuilt")
    else:
        print("Inspire: no ported material in the package, no map written")
    w = Writer(dst.ensure_name)
    w.i32(-1)                       # NetIndex
    w.fname("None")                 # no tagged properties
    w.i32(0)                        # as in RefShaderCache
    w.raw(b"\0")                    # platform: SP_PCD3D_SM3
    w.i32(len(type_crcs))
    for nm, crc in type_crcs:
        w.fname(nm); w.buf += struct.pack("<I", crc)
    patched = [(vf, t, g, body) for (vf, t), (g, body, p) in shaders.items() if p]
    if BISECT == "noshaders":
        patched = []
    if BISECT.startswith("one"):        # a single depth-only shader, original or patched code
        patched = [x for x in patched if x[:2] == ("FGPUSkinVertexFactory", "FDepthOnlyPixelShader")]
    if BISECT.startswith("family_"):    # mesh-family (base pass + light) vs the simple types
        mesh = [x for x in patched if x[1].startswith(("TBasePass", "TLightPixel"))]
        patched = mesh if BISECT == "family_mesh" else [x for x in patched if x not in mesh]
    if BISECT.startswith("only:"):      # comma-separated type-name substrings
        keys = BISECT[5:].split(",")
        patched = [x for x in patched if any(k in x[1] for k in keys)]
    if not BISECT:
        for gname, gsh in glyph_shaders.items():
            seen = set()
            for (vf, t), (g, body, p) in gsh.items():
                if p and g not in seen:
                    seen.add(g); patched.append((vf, t, g, body))
    if not BISECT:
        for (mat, vf), (g, parts) in inspire_bodies.items():
            patched.append((vf, inspire_shaders.BASE_PASS_PS, g, parts))
    print("shaders included:", [(vf[:5], t[:40]) for vf, t, _, _ in patched])
    w.i32(len(patched))
    rebased = 0
    for vf, t, g, parts in patched:
        w.fname(t); w.raw(g)
        skip_pos = len(w.buf); w.i32(0)
        body, n = finish_body(parts, blob_file_offset + len(w.buf))
        rebased += n
        w.raw(body)
        struct.pack_into("<i", w.buf, skip_pos, blob_file_offset + len(w.buf))
    print(f"  {rebased} vertex-factory skip offsets rebased")
    w.i32(len(vf_crcs))
    for nm, crc in vf_crcs:
        w.fname(nm); w.buf += struct.pack("<I", crc)

    # material maps: one per Digi-Jack material object in the target package
    targets = []
    for i, e in enumerate(dst.exports):
        if e["name"] in MATERIALS and dst.obj_path(i + 1).startswith("Quince_Char_Doppelganger.Materials."):
            targets.append(i)
    missing = set(MATERIALS) - {dst.exports[i]["name"] for i in targets}
    if missing:
        print(f"  NOTE: not in the package yet, no map written: {sorted(missing)}")
    if BISECT and BISECT != "full":     # every bisect variant leaves the material maps out
        targets = []
    if BISECT and BISECT != "full":
        glyph_targets = []
    if BISECT and BISECT != "full":
        inspire_targets = []
    w.i32(len(targets) + len(glyph_targets) + len(inspire_targets))
    for ii, iname in inspire_targets:
        sset = inspire_shaders.base_id(iname) + bytes(16)     # a plain Material: Id + four empty arrays
        mesh = inspire_shaders.mesh_map(iname, inspire_bodies)
        w.raw(sset)
        w.i32(ver); w.i32(lic); w.i32(extra)
        skip_pos = len(w.buf); w.i32(0)
        w.i32(0)
        w.i32(len(mesh))
        for vf, ents in mesh.items():
            w.i32(len(ents))
            for t, g in ents:
                w.fname(t); w.raw(g); w.fname(t)
            w.fname(vf)
        w.raw(uuid.uuid4().bytes)
        w.fstring(iname)
        w.raw(sset)
        for lst in inspire_shaders.uniform_sets(iname, Vec, Tex, TexParam):
            w.i32(len(lst))
            for ex in lst:
                w.expr(ex)
        w.raw(b"\0" * 16)
        struct.pack_into("<i", w.buf, skip_pos, blob_file_offset + len(w.buf))
        print(f"  Inspire map for {dst.obj_path(ii + 1)}: {len(mesh)} factories, Id {sset[:16].hex()}")
    for gi, gname in glyph_targets:
        gid, _, _ = GLYPHS[gname]
        sset = gid + bytes(16)                     # a plain Material: Id + four empty static arrays
        w.raw(sset)
        w.i32(ver); w.i32(lic); w.i32(extra)
        skip_pos = len(w.buf); w.i32(0)
        w.i32(0)
        w.i32(len(GLYPH_MAP))
        for vf, ents in GLYPH_MAP.items():
            w.i32(len(ents))
            for t, g in ents:
                w.fname(t); w.raw(glyph_shaders[gname][(vf, t)][0]); w.fname(t)
            w.fname(vf)
        w.raw(uuid.uuid4().bytes)
        w.fstring(gname)
        w.raw(sset)
        for lst in ([Vec("SelectionColor", (0, 0, 0, 1))], [], [Tex(0)], []):   # Mat_Number_K's set
            w.i32(len(lst))
            for ex in lst:
                w.expr(ex)
        w.raw(b"\0" * 16)
        struct.pack_into("<i", w.buf, skip_pos, blob_file_offset + len(w.buf))
        print(f"  glyph map for {dst.obj_path(gi + 1)}: Id {gid.hex()}")
    for i in targets:
        sset = static_set_bytes(dst, i)
        w.raw(sset)
        w.i32(ver); w.i32(lic); w.i32(extra)
        skip_pos = len(w.buf); w.i32(0)
        # body
        w.i32(0)                                   # material-only shaders
        w.i32(len(jack))                           # mesh shader maps
        for vf, ents in jack.items():
            w.i32(len(ents))
            for t, g in ents:
                ng = shaders[(vf, t)][0]
                w.fname(t); w.raw(ng); w.fname(t)
            w.fname(vf)
        w.raw(uuid.uuid4().bytes)                  # shader map Id
        w.fstring("M_DigiJack_Master")
        w.raw(sset)
        for lst in (UNIFORM_VECTORS, UNIFORM_SCALARS, UNIFORM_TEX2D, []):
            w.i32(len(lst))
            for ex in lst:
                w.expr(ex)
        w.raw(b"\0" * 16)
        struct.pack_into("<i", w.buf, skip_pos, blob_file_offset + len(w.buf))
        print(f"  map for {dst.obj_path(i + 1)}: static set {len(sset)} B")
    print(f"blob: {len(w.buf)} B, {len(patched)} patched shaders, "
          f"{len(targets) + len(glyph_targets) + len(inspire_targets)} maps")
    return bytes(w.buf)


# ---------------------------------------------------------------- package integration
def write_package(dst: Package, blob: bytes, out_path: str, existing=None, template_flags=(0, 983040)):
    cls_import = dst.find_import("Engine.ShaderCache")
    if cls_import is None:
        engine_pkg = dst.find_import("Engine")
        core, klass, sc = dst.ensure_name("Core"), dst.ensure_name("Class"), dst.ensure_name("ShaderCache")
        dst.imports.append(struct.pack("<iiiiiii", core, 0, klass, 0, -(engine_pkg + 1), sc, 0))
        cls_import = len(dst.imports) - 1
    blob_off = len(dst.buf)
    if existing is None:
        name_idx = dst.ensure_name(CACHE_EXPORT_NAME)
        entry = struct.pack("<iiiiiiIIiiIi", -(cls_import + 1), 0, 0, name_idx, 0, 0, template_flags[0], template_flags[1],
                            len(blob), blob_off, 0, 0) + bytes(16) + struct.pack("<I", 0)
        export_raw = dst.export_raw + [entry]
    else:
        # refresh: keep the export entry where it is (so no object index moves),
        # just point it at the new blob; the old blob becomes dead bytes until
        # the next UPK Explorer save compacts the file.
        raw = bytearray(dst.export_raw[existing])
        struct.pack_into("<ii", raw, 32, len(blob), blob_off)
        export_raw = list(dst.export_raw)
        export_raw[existing] = bytes(raw)
    names = bytearray()
    for s_, fl in dst.names:
        enc = s_.encode("latin-1") + bytes(1)
        names += struct.pack("<i", len(enc)) + enc + fl
    imports = b"".join(dst.imports)
    exports = b"".join(export_raw)
    n_exports = len(export_raw)

    # Keep the tables inside the original header block (summary .. first
    # export's data) so tools that read [0, TotalHeaderSize) as the header
    # still work; the blob goes at EOF like any export's data. The depends map
    # is all-zero anyway (UPK Explorer already writes a short one), so it just
    # fills whatever is left of the block.
    header_end = dst.header_size
    start = dst.name_off
    need = len(names) + len(imports) + len(exports)
    out = bytearray(dst.buf)
    if start + need <= header_end:
        name_off = start
        import_off = name_off + len(names)
        export_off = import_off + len(imports)
        depends_off = export_off + len(exports)
        out[name_off:header_end] = names + imports + exports + bytes(header_end - depends_off)
        layout = "in header block"
    else:
        # Fallback (UPK Explorer's own saves do the same): name/import/export
        # tables at EOF, but the depends map must stay inside the header block
        #; UPK Explorer reads it as [DependsOffset, TotalHeaderSize) and
        # refuses the file if that range is negative. The engine reads none of
        # this by position.
        out += blob
        name_off = len(out); out += names
        import_off = len(out); out += imports
        export_off = len(out); out += exports
        depends_off = dst.depends_off if dst.summary_pos < dst.depends_off < header_end else header_end - 4
        out[depends_off:header_end] = bytes(header_end - depends_off)
        layout = "relocated to EOF (depends map in header block)"
    if layout == "in header block":
        out += blob
    struct.pack_into("<IiiiIiII", out, dst.summary_pos, dst.flags, len(dst.names), name_off, n_exports, export_off,
                     len(dst.imports), import_off, depends_off)
    gen_pos = _generations_pos(dst)
    gcount, = struct.unpack_from("<i", out, gen_pos)
    if 0 < gcount < 64:
        struct.pack_into("<ii", out, gen_pos + 4 + 12 * (gcount - 1), n_exports, len(dst.names))
    open(out_path, "wb").write(bytes(out))
    print(f"wrote {out_path}: blob at {blob_off} ({len(blob)} B), tables {layout} (names {name_off}, imports {import_off}, exports {export_off}, depends {depends_off})")


def main(src, out):
    dst = Package(src)
    existing = dst.find_export(CACHE_EXPORT_NAME)
    if existing is not None:
        # A UPK Explorer save of a cache-bearing file keeps the export but its
        # absolute offsets are stale: rebuild the blob and re-point the entry.
        print(f"refreshing the existing SeekFreeShaderCache export (#{existing})")
    blob_off = len(dst.buf)
    # names are appended while building, so the blob is built once for real
    blob = build_blob(dst, blob_off)
    write_package(dst, blob, out, existing)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
