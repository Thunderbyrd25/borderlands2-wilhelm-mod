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

FX_CLASSES = {"ParticleSystem", "Material", "MaterialInstanceConstant", "MaterialInstanceTimeVarying", "Texture2D",
              "StaticMesh", "SkeletalMesh", "CoordinatedEffectDefinition"}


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


def closure(src, roots, have, defer=frozenset(), skip=frozenset()):
    """(export paths to copy, sorted; {path: [users]} to find elsewhere: imports BL2 does not load at startup, and
    references in `defer` (objects another source should supply)). References in `skip` are left alone (None)."""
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
                if v in skip or any(v.startswith(k + ".") for k in skip):
                    continue
                if v in defer and v not in have:
                    missing.setdefault(v, []).append(p)
                elif v in paths and v not in take and v not in have:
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


def plan(tps, roots, bl2_root, sources, skip=frozenset()):
    """[(source package path, export paths)] in copy order: BL2 map packages first (BL2's own copies of whatever
    they cook), TPS last (what only TPS has). Resolved level by level, so a dependency of a TPS-only system is still
    taken from BL2 when BL2 has it. Raises when a needed object is in neither."""
    have = bl2_startup_paths(bl2_root)
    srcs = []
    for name in sources:
        path = cooked(bl2_root, name)
        pk = Pkg(path)
        pk.path = path
        srcs.append((pk, {pk.obj_path(j) for j in range(1, len(pk.exports) + 1)}))
    bl2_all = set().union(*(p for _, p in srcs)) if srcs else set()
    t = Pkg(tps)
    t_paths = {t.obj_path(j) for j in range(1, len(t.exports) + 1)}
    taken = {pk.path: set() for pk, _ in srcs}
    t_take, done = set(), set()
    pending = set(roots)
    while pending:
        pending -= done
        # BL2 sources in order, again while one of them still supplies something: a later source's closure can need an
        # object only an earlier one cooks (Outwash_Dynamic's Henry shield -> TundraTrain's Gradient_TopBottom_Dif)
        progress = True
        while progress and pending:
            progress = False
            for pk, paths in srcs:
                present = sorted(w for w in pending if w in paths)
                if not present:
                    continue
                take, missing = closure(pk, present, have | done)
                taken[pk.path] |= set(take)
                done |= set(take) | set(present)
                pending = (pending - set(take) - set(present)) | (set(missing) - done)
                progress = True
        if not pending:
            break
        left = sorted(w for w in pending if w not in t_paths)
        if left:
            raise SystemExit(f"FX objects in neither BL2 source nor TPS: {left}")
        take, missing = closure(t, sorted(pending), have | done, defer=bl2_all - done, skip=skip)
        t_take |= set(take)
        done |= set(take) | pending
        pending = set(missing) - done
    # copy order: a source that supplies an object goes before every source that references it. The copier turns a
    # reference to a path we do not hold YET into an import, which a later export of that path never replaces (the
    # Surveyor's scanner, copied from TundraTrain_Dynamic, kept an import of Mat_Hologram_Flare2 that Grass_P's copy
    # then added as an export: a black square on Wolf's nose, 2026-10-04)
    supplier = {p: pk.path for pk, _ in srcs for p in taken[pk.path]}
    needs = {}
    for pk, _ in srcs:
        refs = set()
        for p in taken[pk.path]:
            out_refs = set()
            try:
                _refs(wi.export_props(pk, pk.find(p)), out_refs)
            except Exception:  # noqa: BLE001
                pass
            out_refs.update(material_tail_textures(pk, pk.find(p)))
            refs |= {supplier[v] for v in out_refs if v in supplier and supplier[v] != pk.path}
        needs[pk.path] = refs
    order, left = [], [pk.path for pk, _ in srcs if taken[pk.path]]
    while left:
        ready = [s for s in left if not (needs[s] & set(left))]
        if not ready:
            raise SystemExit(f"FX sources reference each other's objects in a cycle: {[(s, needs[s]) for s in left]}")
        order += ready
        left = [s for s in left if s not in ready]
    out = [(path, sorted(taken[path])) for path in order]
    out.append((tps, sorted(t_take)))
    return out


if __name__ == "__main__":
    import wilhelm_gate as wg
    tps = os.path.join(wi.REPO, "work", "tps", "GD_Enforcer_Streaming_SF.upk")
    for path, take in plan(tps, wg.FX_ROOTS, wi.BL2_DEFAULT, wg.BL2_FX_SOURCES, frozenset(wg.SKIP_PATHS)):
        pk = Pkg(path)
        tops = [p for p in take if pk.class_of(pk.find(p)).split(".")[-1] in FX_CLASSES]
        print(f"== {os.path.basename(path)}: {len(take)} exports")
        for p in tops:
            print(f"   {pk.class_of(pk.find(p)).split('.')[-1]:26s} {p}")
