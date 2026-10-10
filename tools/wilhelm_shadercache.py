"""
One BL2 SeekFreeShaderCache from SEVERAL TPS source caches. BL2 loads one cache per package (the export named
SeekFreeShaderCache), and Wilhelm's materials come from two TPS files with their own caches: GD_Enforcer_Streaming_SF
(the drones, Saint's tree's effects ...) and Startup (the Vengeance Cannon's muzzle flash, FX_CO_Wep_Laser, 2026-10-10).

build() is the Claptastic Voyage mod's cv_shadercache.build (forked here, not edited there) taking a list of sources:
each source's maps are filtered by its own keep predicate, its shaders resolved by GUID in its own cache and its
FNames read from its own name table. With one source the bytes are exactly cv_shadercache.build's (checked against it).
Across sources:
  * a map key is written once: the first source that has it wins (add_cache hands each wanted key to the first
    source holding it, exactly or ignoring bOverride);
  * a shader GUID is converted once: a GUID already converted (or twinned to BL2's) from an earlier source is
    reused; a GUID whose type, bytecode or vertex factory differs between sources is an error (a map would draw
    another shader). Bodies under one GUID do differ in FName indices and absolute offsets (_fingerprint).
Container order: every source's converted shaders, then every source's fog-density variants, BL2's vertex-factory
CRC map, every source's maps.

add_cache() is the Lawbringer mod's nisha_shaders.add_cache (forked) over several sources, with the material filter
passed in.
"""
import collections
import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CV_TOOLS = os.path.join(os.path.dirname(REPO), "borderlands2-claptastic-voyage-mod", "tools")
NISHA_TOOLS = os.path.join(os.path.dirname(REPO), "borderlands2-lawbringer-mod", "tools")
sys.path.insert(0, CV_TOOLS)
sys.path.insert(0, NISHA_TOOLS)
import cv_shadercache as cs                          # noqa: E402
import cv_shaders                                    # noqa: E402
from cvpkg import Package                            # noqa: E402

CACHE_NAME = "SeekFreeShaderCache"
TRANSLUCENT_BLENDS = {"BLEND_Translucent", "BLEND_Additive", "BLEND_Modulate", "BLEND_ModulateAndAdd",
                      "BLEND_AlphaComposite", "BLEND_DitheredTranslucent"}
Bad = cs.Bad
Walk = cs.Walk


class Source:
    """One TPS package's shader cache."""

    def __init__(self, path_or_pkg, label=None):
        self.pkg = path_or_pkg if isinstance(path_or_pkg, Package) else Package(path_or_pkg)
        self.label = label or os.path.basename(getattr(self.pkg, "path", "") or str(path_or_pkg))
        self.ce = next(x for x in self.pkg.exports if self.pkg.class_leaf(x.index) == "ShaderCache" and x.size > 100)
        self.sname = lambda i: self.pkg.names[i]
        self.blob = cs.ShaderCacheBlob(bytes(self.pkg.buf[self.ce.off:self.ce.off + self.ce.size]), self.ce.off,
                                       self.sname)
        if self.blob.end != self.ce.size:
            raise Bad(f"{self.label}: TPS cache parsed to {self.blob.end} of {self.ce.size} bytes")
        self.keys = {m[0] for m in self.blob.maps}


def _map_shaders(src, bs):
    """[(TPS type, guid)] per mesh map of the map body at bs, and the vertex factory names."""
    w = Walk(src.blob.b, bs, src.sname, lambda s: 0)
    if w.i32() != 0:
        raise Bad("map with material-only shaders")
    out = []
    for _ in range(w.i32()):
        pairs = []
        for _ in range(w.i32()):
            t = w.name()
            g = w.raw(16)
            w.name()
            pairs.append((t, g))
        out.append((pairs, w.name()))
    return out


def _fingerprint(src, g):
    """A shader as two caches can share it under one GUID: its type, its bytecode and its vertex factory. The rest of
    a body differs between files without meaning another shader: FName indices (each file's own table) and the
    absolute end offset of its vertex factory parameters (2026-10-10: GD_Enforcer_Streaming_SF and TPS Startup share
    363 GUIDs, every one with the same type, code and vertex factory)."""
    t, s, e = src.blob.shaders[g]
    body = src.blob.b[s:e]
    n, = struct.unpack_from("<i", body, 2)
    return t, hashlib.sha1(body[6:6 + n]).digest(), cs.tps_vf_name(body, t, src.sname)


def build(sources, dst: Package, blob_file_off: int, log: collections.Counter, per_source=None):
    """BL2-format SeekFreeShaderCache bytes for `dst` from [(Source, keep predicate or None)], placed at
    blob_file_off. per_source: optional {label: Counter} filled with each source's own counts."""
    db = cs.bl2_db()
    per_source = per_source if per_source is not None else {}
    plans = []                          # (src, needed maps)
    taken_keys = set()
    replace = {}                        # guid -> BL2 guid (twin)
    transplant = {}                     # guid -> (TPS type, src)
    body_hash = {}                      # guid -> (fingerprint, source label) where it was first taken
    for src, keep in sources:
        rep = per_source.setdefault(src.label, collections.Counter())
        tps = src.blob
        engine_ids = set()
        for x in src.pkg.exports:
            if src.pkg.class_leaf(x.index) == "Material" and src.pkg.path(x.index).split(".", 1)[0].startswith("Engine"):
                d = bytes(src.pkg.buf[x.off:x.off + x.size])
                engine_ids |= {m[0][0] for m in tps.maps if m[0][0] in d}
        needed = [m for m in tps.maps if m[0] not in db["keys"] or m[0][0] not in engine_ids]
        if keep is not None:
            rep["maps not asked for"] += len([m for m in needed if not keep(m[0])])
            needed = [m for m in needed if keep(m[0])]
        dup = [m for m in needed if m[0] in taken_keys]
        if dup:
            rep["maps an earlier source wrote (skipped)"] += len(dup)
            needed = [m for m in needed if m[0] not in taken_keys]
        taken_keys |= {m[0] for m in needed}
        rep["maps in TPS cache"] += len(tps.maps)
        rep["maps BL2 also has (written anyway)"] += sum(1 for m in needed if m[0] in db["keys"])
        rep["maps left to BL2 (engine materials)"] += len(tps.maps) - len(needed) - len(dup)
        rep["maps written"] += len(needed)
        n_rep, n_tr, shared = 0, 0, set()
        for key, kp, vers, bs, be in needed:
            for pairs, _vf in _map_shaders(src, bs):
                for t, g in pairs:
                    if g in tps.shaders and g in body_hash and src.label != body_hash[g][1]:
                        if _fingerprint(src, g) != body_hash[g][0]:
                            raise Bad(f"{src.label}: shader {g.hex()} differs from {body_hash[g][1]}'s same GUID")
                        shared.add(g)
                    if g in replace or g in transplant:
                        continue
                    if g not in tps.shaders:
                        rep["referenced shaders not in this cache"] += 1
                        continue
                    body, _ = tps.body(g)
                    body_hash[g] = (_fingerprint(src, g), src.label)
                    tw = cs.find_twin(db, t, body, src.sname)
                    if tw:
                        replace[g] = tw
                        n_rep += 1
                    else:
                        transplant[g] = (t, src)
                        n_tr += 1
        rep["shaders shared with an earlier source (same type, code, vertex factory)"] += len(shared)
        rep["shaders referenced from BL2's cache"] += n_rep
        rep["shaders converted"] += n_tr
        plans.append((src, needed))
    for rep in per_source.values():
        log.update(rep)

    out = bytearray()
    W = lambda b: out.extend(b)   # noqa: E731
    dname = lambda s: struct.pack("<ii", dst.ensure_name(s), 0)   # noqa: E731
    W(struct.pack("<i", -1)); W(dname("None")); W(struct.pack("<i", 0)); W(b"\0")
    W(struct.pack("<i", len(db["type_crcs"])))
    for nm, crc in db["type_crcs"]:
        W(dname(nm)); W(struct.pack("<I", crc))
    conv_log = []
    failed = set()
    written = 0
    W(struct.pack("<i", 0))
    count_pos = len(out) - 4
    bl2_vfs = {n for n, _ in db["vf_crcs"]}
    for g, (t, src) in transplant.items():
        body, body_abs = src.blob.body(g)
        vf = cs.tps_vf_name(body, t, src.sname)
        if vf is not None and vf not in bl2_vfs:
            log[f"shader left out: vertex factory {vf} not in BL2"] += 1
            failed.add(g)
            continue
        try:
            dst_body_abs = blob_file_off + len(out) + 8 + 16 + 4
            new, _ = cv_shaders.convert_body(body, t, body_abs, src.sname, dst.ensure_name, dst_body_abs, conv_log)
        except cv_shaders.Unsupported as ex:
            log[f"shader not converted: {str(ex)[:60]}"] += 1
            failed.add(g)
            continue
        W(dname(cv_shaders.bl2_type(t))); W(g)
        end_pos = len(out); W(struct.pack("<i", 0))
        W(new)
        struct.pack_into("<i", out, end_pos, blob_file_off + len(out))
        written += 1
    # fog-volume density variants (cv_shadercache.build): per source, in its order; a GUID once
    density = {}
    known_types = {nm for nm, _ in db["type_crcs"]}
    for src, needed in plans:
        want = {}
        for key, kp, vers, bs, be in needed:
            translucent = key[0] in cs.TRANSLUCENT_IDS
            for pairs, _vf in _map_shaders(src, bs):
                for t_, g_ in pairs:
                    if g_ in failed or not (t_ == cs.DENSITY_SOURCE_TYPE or translucent):
                        continue
                    vs = cs.density_variants(t_)
                    if vs:
                        want.setdefault(g_, (t_, set()))[1].update(vs)
        for g in sorted(want):
            if g in density:
                continue
            src_type, dtypes = want[g]
            body, body_abs = src.blob.body(g)
            for dt in sorted(dtypes):
                if dt not in known_types:
                    continue
                ng = hashlib.md5(g + dt.encode()).digest()
                dst_body_abs = blob_file_off + len(out) + 8 + 16 + 4
                new, _ = cv_shaders.convert_body(body, src_type, body_abs, src.sname, dst.ensure_name, dst_body_abs)
                n_code, = struct.unpack_from("<i", new, 2)
                tail = 6 + n_code
                if new[tail + 12:tail + 28] != g:
                    raise Bad("density variant: GUID not where the base layout puts it")
                new = bytearray(new)
                new[tail + 12:tail + 28] = ng
                struct.pack_into("<ii", new, tail + 28, dst.ensure_name(dt), 0)
                new += bytes(6 * 6)
                W(dname(dt)); W(ng)
                end_pos = len(out); W(struct.pack("<i", 0))
                W(new)
                struct.pack_into("<i", out, end_pos, blob_file_off + len(out))
                written += 1
                density.setdefault(g, []).append((dt, ng))
    log["fog density variants written"] += sum(len(v) for v in density.values())
    struct.pack_into("<i", out, count_pos, written)
    for kind, typ, _ in conv_log:
        log[f"bound parameter dropped: {kind}"] += 1
    W(struct.pack("<i", len(db["vf_crcs"])))
    for nm, crc in db["vf_crcs"]:
        W(dname(nm)); W(struct.pack("<I", crc))
    W(struct.pack("<i", sum(len(n) for _, n in plans)))
    for src, needed in plans:
        tb, sname = src.blob.b, src.sname
        for key, kp, vers, bs, be in needed:
            kw = Walk(tb, kp, sname, dst.ensure_name)
            kw.static_set()
            W(kw.out)
            W(struct.pack("<iii", vers[0], vers[1], cs.GAME_VERSION))
            end_pos = len(out); W(struct.pack("<i", 0))
            w = Walk(tb, bs, sname, dst.ensure_name)
            w.i32()
            count_at = len(w.out)
            kept = 0
            for _ in range(w.i32()):
                start = len(w.out)
                ok = True
                n_at = len(w.out)
                n_pairs = w.i32()
                extra = []
                for _ in range(n_pairs):
                    w.name(rename=cv_shaders.bl2_type)
                    g0 = len(w.out)
                    g = w.raw(16)
                    extra += density.get(g, [])
                    if g in replace:
                        w.out[g0:g0 + 16] = replace[g]
                    ok = ok and g not in failed
                    w.name(rename=cv_shaders.bl2_type)
                vf_at = len(w.out)
                vf = w.name()
                if extra and vf in bl2_vfs:
                    ins = b"".join(dname(dt) + ng + dname(dt) for dt, ng in extra)
                    w.out[vf_at:vf_at] = ins
                    struct.pack_into("<i", w.out, n_at, n_pairs + len(extra))
                if ok and vf in bl2_vfs:
                    kept += 1
                else:
                    del w.out[start:]
                    log[f"mesh maps left out ({vf if vf not in bl2_vfs else 'unconvertible shader'})"] += 1
            struct.pack_into("<i", w.out, count_at, kept)
            w.raw(16)                       # map GUID
            w.fstring()
            w.static_set()
            for _ in range(cs.UNIFORM_LISTS):
                for _ in range(w.i32()):
                    w.expr()
            if w.p != be:
                raise Bad(f"map body walked to {w.p - bs} of {be - bs} bytes")
            W(w.out)
            struct.pack_into("<i", out, end_pos, blob_file_off + len(out))
    return bytes(out)


# ------------------------------------------------------------------ nisha_shaders.add_cache over several sources
def fx_keys(pkg: Package, bases: set, is_fx) -> dict:
    """nisha_shaders.fx_keys with the material filter passed in."""
    out = collections.defaultdict(list)
    for x in pkg.exports:
        cls = pkg.class_leaf(x.index)
        if cls not in ("Material", "MaterialInstanceConstant") or not x.size or not is_fx(pkg, x.index):
            continue
        d = bytes(pkg.buf[x.off:x.off + x.size])
        if cls == "Material":
            for b in bases:
                if b in d:
                    out[(b, (), (), (), ())].append(pkg.path(x.index))
            continue
        try:
            pr = pkg.prop(x.index, "bHasStaticPermutationResource")
        except ValueError:
            continue
        if not pr or not pkg.buf[pr[2]]:
            continue
        for p in range(len(d) - 32, -1, -1):
            if d[p:p + 16] not in bases:
                continue
            try:
                key, q = cs.static_key(d, p, lambda k: pkg.names[k])
            except Exception:  # noqa: BLE001
                continue
            if q == len(d):
                out[key].append(pkg.path(x.index))
                break
        else:
            out[("?", pkg.path(x.index))].append(pkg.path(x.index))
    return out


def translucent_ids(src: Source, ids: set) -> set:
    """Of `ids`, the ids of the source's translucent Materials (their maps get the fog-density variants)."""
    out = set()
    for x in src.pkg.exports:
        if src.pkg.class_leaf(x.index) != "Material" or not x.size:
            continue
        if str(src.pkg.prop_value(x.index, "BlendMode")) not in TRANSLUCENT_BLENDS:
            continue
        d = bytes(src.pkg.buf[x.off:x.off + x.size])
        out |= {i for i in ids if i in d}
    return out


def add_cache(in_path: str, out_path: str, tps_paths, is_fx, log=print) -> dict:
    """A SeekFreeShaderCache export added to in_path: the maps of every effect material (is_fx) whose key BL2's
    RefShaderCache lacks, each from the first of tps_paths whose cache has it (exactly, or ignoring bOverride)."""
    db = cs.bl2_db()
    srcs = [Source(p, os.path.basename(p)) for p in tps_paths]
    dst = Package(in_path)
    if any(dst.class_leaf(x.index) == "ShaderCache" for x in dst.exports):
        raise SystemExit(f"{in_path} already has a shader cache")
    before = {x.index: bytes(dst.buf[x.off:x.off + x.size]) for x in dst.exports}

    bases = set().union(*({m[0][0] for m in s.blob.maps} for s in srcs)) | {k[0] for k in db["keys"]}
    ours = fx_keys(dst, bases, is_fx)
    unfound = sorted(p for k, ps in ours.items() if k[0] == "?" for p in ps)
    want = {k for k in ours if k[0] != "?" and k not in db["keys"]}
    left = set(want)
    sources = []
    translucent = set()
    for s in srcs:
        norm = {}
        for m in s.blob.maps:
            norm.setdefault(cs.norm_key(m[0]), m[0])
        keep_keys, got = set(), set()
        for k in left:
            if k in s.keys:
                keep_keys.add(k)
                got.add(k)
            if cs.norm_key(k) in norm:
                keep_keys.add(norm[cs.norm_key(k)])
                got.add(k)
        left -= got
        translucent |= translucent_ids(s, {k[0] for k in keep_keys})
        sources.append((s, (lambda kk: (lambda k: k in kk))(keep_keys)))
    cs.TRANSLUCENT_IDS = translucent
    rep = collections.Counter()
    per = {}
    off = len(dst.buf)
    blob = build(sources, dst, off, rep, per)
    stats = cs.verify(blob, off, lambda i: dst.names[i])
    cls = dst.ensure_import("Engine.ShaderCache", "Core", "Class")
    idx = dst.add_export(cls, 0, CACHE_NAME, blob, flags=srcs[0].pkg.exports[srcs[0].ce.index - 1].flags)
    if dst.exports[idx - 1].off != off:
        raise SystemExit("the cache did not land where its offsets say")
    cs.align_static_overrides(dst, idx, rep)
    dst.save(out_path)

    chk = Package(out_path)
    moved = [chk.path(i) for i, d in before.items()
             if (chk.exports[i - 1].off, chk.exports[i - 1].size) != (dst.exports[i - 1].off, len(d))]
    if moved:
        raise SystemExit(f"{len(moved)} exports moved: {moved[:5]}")
    ce2 = next(x for x in chk.exports if chk.class_leaf(x.index) == "ShaderCache")
    cs.verify(bytes(chk.buf[ce2.off:ce2.off + ce2.size]), ce2.off, lambda i: chk.names[i])
    written = {m[0] for m in cs.ShaderCacheBlob(bytes(chk.buf[ce2.off:ce2.off + ce2.size]), ce2.off,
                                                lambda i: chk.names[i]).maps}
    after = fx_keys(chk, bases, is_fx)
    missing = sorted((ps[0], k[0].hex() if isinstance(k[0], bytes) else k[0]) for k, ps in after.items()
                     if k[0] != "?" and k not in db["keys"] and k not in written)
    for k, v in sorted(rep.items()):
        log(f"  {v:5d}  {k}")
    for label, r in per.items():
        log(f"  from {label}: " + ", ".join(f"{k} {r[k]}" for k in ("maps written", "shaders converted",
                                                                   "shaders referenced from BL2's cache")))
    log(f"  cache: {stats['shaders']} shaders, {stats['maps']} maps, {stats['map refs']} map refs; "
        f"{len(blob)} bytes at {off}")
    log(f"  effect materials: {sum(len(v) for v in after.values())}, keys {len(after)}, "
        f"BL2's {sum(1 for k in after if k in db['keys'])}, ours {sum(1 for k in after if k in written)}")
    if unfound:
        log(f"  static MICs whose static set was not found: {unfound}")
    if missing:
        log(f"  WITHOUT A SHADER MAP (draw the default material): {missing}")
    return {"missing": missing, "unfound": unfound, "stats": stats, "keys": after, "written": written,
            "bl2_keys": db["keys"]}
