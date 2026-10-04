"""
The FX closure of Wilhelm's ported effects: particle systems and every material, texture and mesh they reach in a
source package, so the copier links them instead of leaving None (it maps a reference to a source export it does
not copy to None).

    python tools/wilhelm_fx.py            # report the closure of FX_ROOTS over TPS's GD_Enforcer_Streaming_SF

A reference stays an import when BL2 loads that object at startup (an export of Startup.upk or WillowGame.upk,
both always loaded); otherwise the export is copied. Wolf's rockets are the Loader's effects, and the Loader is a
BL2 enemy: their materials are BL2 materials whose ids are keys of BL2's RefShaderCache, so they draw with BL2's
own shaders. Textures copied from TPS keep TPS .tfc offsets and are re-inlined by the gate (step 8).

Where BL2 cooks the same object into a map package, BL2's copy is taken instead of TPS's (plan()): it is BL2-
serialized and its static-permutation key is the one BL2's cache holds. TPS's copies of Mati_Dirtkick2 and
Math_Based_Spark_Glint_Inst carry permutation keys BL2 does not have, even ignoring the bOverride flags (they
would draw the default material; checked against the RefShaderCache with the CV port's cv_shadercache.bl2_db,
2026-10-04). Every other material here has its id among the RefShaderCache keys.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "upktools"))
import wilhelm_inventory as wi                      # noqa: E402
from upk_dump_props import Pkg                      # noqa: E402

FX_CLASSES = {"ParticleSystem", "Material", "MaterialInstanceConstant", "Texture2D", "StaticMesh"}


def _refs(v, out):
    if isinstance(v, str):
        out.add(v)
    elif isinstance(v, dict):
        for x in v.values():
            _refs(x, out)
    elif isinstance(v, list):
        for x in v:
            _refs(x, out)


def material_tail_textures(pk, j):
    """The object paths of a cooked material's UniformExpressionTextures (its native tail; see the copier's
    remap_material_tail)."""
    if pk.class_of(j).split(".")[-1] not in ("Material", "MaterialInstanceConstant"):
        return []
    size, off = pk.exports[j - 1][-2], pk.exports[j - 1][-1]
    end = wi._props_end(pk, off + 4, off + size)
    if end + 36 > off + size:
        return []
    c0, c1, _ = struct.unpack_from("<iii", pk.t, end)
    if c0 or c1:
        return []
    q = end + 12 + 16 + 4
    n, = struct.unpack_from("<i", pk.t, q)
    q += 4
    if not 0 <= n <= 64:
        return []
    return [pk.full_path(struct.unpack_from("<i", pk.t, q + 4 * k)[0]) for k in range(n)]


def closure(src, roots, have):
    """(export paths to copy, sorted; {import path: [users]} BL2 does not load at startup)."""
    paths = {src.obj_path(j): j for j in range(1, len(src.exports) + 1)}
    imports = {src.full_path(-(i + 1)) for i in range(len(src.imports))}
    take, todo, missing = set(), list(roots), {}
    while todo:
        r = todo.pop()
        if r in take:
            continue
        for p in [p for p in paths if p == r or p.startswith(r + ".")]:
            take.add(p)
            out = set()
            try:
                _refs(wi.export_props(src, paths[p]), out)
            except Exception:  # noqa: BLE001
                pass
            out.update(material_tail_textures(src, paths[p]))
            for v in out:
                if v in paths and v not in take and v not in have:
                    if src.class_of(paths[v]).split(".")[-1] in FX_CLASSES:
                        todo.append(v)
                elif v in imports and v not in have and v.count(".") >= 2:
                    missing.setdefault(v, []).append(p)
    return sorted(take), missing


def inflate_any(src, dst):
    """A decompressed copy of a cooked package (fully compressed ones too: Startup, WillowGame), made once."""
    if not os.path.exists(dst):
        import upk_decompress_full as full
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if full.is_fully_compressed(src):
            with open(dst, "wb") as fh:
                fh.write(full.decompress(src))
        else:
            wi.inflate(src, dst)
    return dst


def cooked(bl2_root, name):
    return inflate_any(os.path.join(bl2_root, "WillowGame", "CookedPCConsole", name + ".upk"),
                       os.path.join(wi.REPO, "work", "bl2", name + ".upk"))


def bl2_startup_paths(bl2_root):
    """Object paths BL2 always has loaded: the exports of Startup.upk and WillowGame.upk."""
    have = set()
    for name in ("Startup", "WillowGame"):
        pk = Pkg(cooked(bl2_root, name))
        have.update(pk.obj_path(j) for j in range(1, len(pk.exports) + 1))
    return have


def plan(tps, roots, bl2_root, sources):
    """[(source package path, export paths)] in copy order: BL2 map packages first (BL2's own copies of whatever
    they cook), TPS last (what only TPS has). Raises when a needed object is in neither."""
    have = bl2_startup_paths(bl2_root)
    t = Pkg(tps)
    t_take, t_missing = closure(t, roots, have)
    tops = {p for p in t_take if t.class_of(t.find(p)).split(".")[-1] in FX_CLASSES}
    want = tops | set(t_missing)
    out, taken = [], set()
    for name in sources:
        path = cooked(bl2_root, name)
        pk = Pkg(path)
        paths = {pk.obj_path(j) for j in range(1, len(pk.exports) + 1)}
        present = sorted(w for w in want if w in paths)
        if not present:
            continue
        take, missing = closure(pk, present, have | taken)
        out.append((path, take))
        taken |= set(take)
        want = (want - set(take)) | (set(missing) - taken)
    tps_roots = sorted(w for w in want if w in tops)
    left = sorted(w for w in want if w not in tops)
    if left:
        raise SystemExit(f"FX objects in neither BL2 source nor TPS: {left}")
    take, _ = closure(t, tps_roots, have | taken)
    out.append((tps, take))
    return out


if __name__ == "__main__":
    import wilhelm_gate as wg
    tps = os.path.join(wi.REPO, "work", "tps", "GD_Enforcer_Streaming_SF.upk")
    for path, take in plan(tps, wg.FX_ROOTS, wi.BL2_DEFAULT, wg.BL2_FX_SOURCES):
        pk = Pkg(path)
        tops = [p for p in take if pk.class_of(pk.find(p)).split(".")[-1] in FX_CLASSES]
        print(f"== {os.path.basename(path)}: {len(take)} exports")
        for p in tops:
            print(f"   {pk.class_of(pk.find(p)).split('.')[-1]:26s} {p}")
