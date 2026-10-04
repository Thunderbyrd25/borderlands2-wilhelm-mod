"""Shader maps for the three Inspire materials imported from The Pre-Sequel.

Why this exists: `Quince_FX.Materials.M_FX_Inspire_Rainbow`, `M_FX_Inspired` and `M__FX_Sparkles`
are custom shader graphs. Borderlands 2 has no master that reproduces them, and every substitution
tried on a stock master was wrong in a way that the disassembly explains. The rainbow's pixel shader
is twenty instructions:

    texld  r0, v0, s1         the mask at the sprite's own UV, doubled into the alpha
    nrm    r0.xyz, v2         the interpolated direction
    texld  r0, r0, s2         the cube map by that direction, which is where the colour comes from
    texld  r1, r1, s0         the ramp, V doubled
    mad    r0.xyz, r0, v1, r1 cube x particle colour + ramp

so the spread of hue across the sweep is a cube map lookup, and nothing in Borderlands 2's set of
masters samples a cube map for a particle's colour.

The Pre-Sequel keeps every material's compiled shader inside its own package (it ships no
RefShaderCache at all), so its bytecode is readable, and D3D9 bytecode is portable between the two
engine builds even though the FShader body around it is not. What is not portable is the shader
type set: Borderlands 2 splits `TBasePassVertexShaderFNoLightMapPolicy` into four density-policy
variants, twelve shaders per vertex factory against the Pre-Sequel's nine. So the map written here
is a Borderlands 2 map, borrowing its generic shaders wholesale, with only the base pass pixel
shader replaced by the Pre-Sequel's code.

`M_FX_WaterSplash_Droplets` (reference cache map 790) is a structural twin of the rainbow material:
the same four vertex factories, one base pass pixel shader shared across the three particle ones,
no static parameters, and the same uniform layout of a SelectionColor vector, two 2D textures and
one cube. Its pixel shader also declares the Pre-Sequel's registers exactly (s0, s1, s2, c8), so its
body's head and tail can be reused around the imported code without touching the parameter map.
`Mat_JellySplatter` (map 20) does the same for `FLocalVertexFactory`.

The measurements behind all of this are in inspire_shader_maps.json (the material Ids, the vertex
factories and every shader reference), inspire_generic_guids.json (map 790's shaders) and
inspire_tail_donors.json (the per-factory tail donors). digijack_shadercache.py calls into here.
"""
import json
import os
import struct
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
TPS_PACKAGE = os.path.join(HERE, "..", "..", "extracted-assets", "decompressed",
                           "Quince_Doppel_Streaming_SF.dec.upk")
BASE_PASS_PS = "TBasePassPixelShaderFNoLightMapPolicySkyLight"

MATERIALS = ("M_FX_Inspire_Rainbow", "M_FX_Inspired", "M__FX_Sparkles")

# Only the rainbow is written for now, and it is the one that matters: the sparks already draw
# correctly on a stock master (the Pre-Sequel's own M__FX_Sparkles samples the same
# Round_Flare_Sun_Dif we do) and so does the word. The other two also reach for vertex factories the
# donor map does not cover, FParticleDynamicParameter for the word and FParticleBeamTrail for the
# sparks, so each needs a tail donor of its own before its map can be written.
PORT = ("M_FX_Inspire_Rainbow",)


def _load(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return json.load(fh)


def config():
    """Everything measured, as one dict; raises if a file is missing rather than writing a wrong map."""
    return {"maps": _load("inspire_shader_maps.json"),
            "generic": _load("inspire_generic_guids.json"),
            "donors": _load("inspire_tail_donors.json")}


def tps_base_pass_code():
    """{material: {vertex factory: bytes}} for the Pre-Sequel's base pass pixel shaders."""
    from upk_shadermap import Cache
    cache = Cache(TPS_PACKAGE)
    maps = _load("inspire_shader_maps.json")
    out = {}
    for mat, info in maps.items():
        per_vf = {}
        for vf, ents in info["vertex_factories"].items():
            ent = next((e for e in ents if e["type"] == BASE_PASS_PS), None)
            if ent is None:
                continue
            kind, code = cache.code(bytes.fromhex(ent["guid"]))
            assert code, f"{mat}/{vf}: no bytecode behind {ent['guid']}"
            assert kind == "ps_3_0", f"{mat}/{vf}: {kind}, expected ps_3_0"
            per_vf[vf] = code
        out[mat] = per_vf
    return out


def new_bodies(ref, D, index, allowed, name_of, remap_tail_names, shader_code):
    """{(material, vertex factory): (guid, parts)} for the base pass pixel shaders we replace.

    `parts` is the shape finish_body takes, so these go through the same path as the patched
    Digi-Jack shaders: the donor's two-byte head and its tail with a fresh Id, around the
    Pre-Sequel's code."""
    cfg = config()
    code_by = tps_base_pass_code()
    ref_base = ref.exports[0]["off"]
    out = {}
    for mat in PORT:
        for vf, donor in cfg["donors"].items():
            code = code_by.get(mat, {}).get(vf)
            if code is None:
                continue                       # this material does not use that factory
            dguid = bytes.fromhex(donor["guid"])
            typ, s, e = index[dguid]
            assert typ == BASE_PASS_PS, f"donor for {vf} is {typ}"
            body = D[s:e]
            dcode, tail = shader_code(body)
            assert tail[12:28] == dguid, f"{vf}: donor Id not at tail+12"
            new_guid = uuid.uuid4().bytes
            new_tail, hits = remap_tail_names(tail[:12] + new_guid + tail[28:], ref, allowed, name_of)
            names = [n for _, n in hits]
            assert BASE_PASS_PS in names, f"{mat}/{vf}: tail names {names}"
            out[(mat, vf)] = (new_guid, (body[:2], code, new_tail,
                                         ref_base + s + 6 + len(dcode), ref_base + e))
    return out


def uniform_sets(mat, Vec, Tex, TexParam):
    """The Pre-Sequel's own uniform expression sets, read back from its maps."""
    sets = config()["maps"][mat]["uniform"]
    built = {"vector": [], "scalar": [], "tex2d": [], "texcube": []}
    for key, entries in sets.items():
        for e in entries:
            if e.startswith("Vec["):
                built[key].append(Vec(e[4:-1], (0.0, 0.0, 0.0, 1.0)))
            elif e.startswith("Tex#"):
                built[key].append(Tex(int(e[4:])))
            elif e.startswith("TexParam["):
                name, idx = e[9:].split("]#")
                built[key].append(TexParam(name, int(idx)))
            else:
                raise ValueError(f"{mat}: uniform expression {e!r} has no writer here")
    return [built["vector"], built["scalar"], built["tex2d"], built["texcube"]]


def mesh_map(mat, bodies):
    """{vertex factory: [(type, guid)]} for one material: Borderlands 2's own shaders, with the
    base pass pixel shader swapped for ours."""
    cfg = config()
    generic = cfg["generic"]["vertex_factories"]
    want = set(cfg["maps"][mat]["vertex_factories"])
    missing = want - set(generic)
    # a map that answers for some of a material's factories and not others is worse than no map:
    # the engine would find the material mapped and then have no shader for the factory it needs
    assert not missing, f"{mat}: no donor shaders for {sorted(missing)}"
    out = {}
    for vf, ents in generic.items():
        if vf not in want:
            continue
        row = []
        for t, g in ents:
            if t == BASE_PASS_PS:
                new = bodies.get((mat, vf))
                assert new is not None, f"{mat}/{vf}: no replacement pixel shader"
                row.append((t, new[0]))
            else:
                row.append((t, bytes.fromhex(g)))
        out[vf] = row
    return out


def base_id(mat):
    return bytes.fromhex(config()["maps"][mat]["base_id"])
