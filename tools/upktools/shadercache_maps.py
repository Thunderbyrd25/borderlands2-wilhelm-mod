"""Decoder for a cooked FMaterialShaderMap body (BL2 RefShaderCache material map)."""
import struct

def make_decoder(pkg, B):
    def fname(at):
        a, b = struct.unpack_from("<ii", B, at)
        return pkg.name(a) + (f"_{b-1}" if b else ""), at + 8
    def expr(p):
        t, p = fname(p)
        k = t.replace("FMaterialUniformExpression", "")
        if k == "Constant":
            r, g, b, a = struct.unpack_from("<4f", B, p); p += 16; vt = B[p]; p += 1
            return f"Const({r:g},{g:g},{b:g},{a:g})", p
        if k == "VectorParameter":
            n, p = fname(p); r, g, b, a = struct.unpack_from("<4f", B, p); p += 16
            return f"Vec[{n}]", p
        if k == "ScalarParameter":
            n, p = fname(p); v, = struct.unpack_from("<f", B, p); p += 4
            return f"Scalar[{n}]", p
        if k == "Texture":
            i, = struct.unpack_from("<i", B, p); p += 4
            return f"Tex#{i}", p
        if k == "TextureParameter":
            n, p = fname(p); i, = struct.unpack_from("<i", B, p); p += 4
            return f"TexParam[{n}]#{i}", p
        if k == "FlipBookTextureParameter":
            n, p = fname(p); i, = struct.unpack_from("<i", B, p); p += 4
            return f"FlipBook[{n}]#{i}", p
        if k in ("Time", "RealTime", "FractionOfSecond"):
            return k, p
        if k == "Sine":
            x, p = expr(p); c, = struct.unpack_from("<i", B, p); p += 4
            return f"{'cos' if c else 'sin'}({x})", p
        if k in ("Periodic", "Floor", "Ceil", "Frac", "Abs", "SquareRoot", "Length", "Saturate"):
            x, p = expr(p); return f"{k.lower()}({x})", p
        if k == "FoldedMath":
            a, p = expr(p); b, p = expr(p); op = B[p]; p += 1
            return f"({a} {['+','-','*','/','dot'][op] if op < 5 else op} {b})", p
        if k in ("Min", "Max", "Fmod"):
            a, p = expr(p); b, p = expr(p); return f"{k.lower()}({a},{b})", p
        if k == "AppendVector":
            a, p = expr(p); b, p = expr(p); n, = struct.unpack_from("<i", B, p); p += 4
            return f"append({a},{b},{n})", p
        if k == "Clamp":
            a, p = expr(p); b, p = expr(p); c, p = expr(p); return f"clamp({a},{b},{c})", p
        raise ValueError(f"unknown expr type {t} @ {p}")
    return fname, expr

def decode_map_body(pkg, B):
    """Returns dict: mesh maps {vf: [(type, guid)]}, friendly name, uniform sets."""
    from upk_import_shadercache import read_fstring
    fname, expr = make_decoder(pkg, B)
    p = 0
    nmat, nmesh = struct.unpack_from("<ii", B, 0); p = 8
    assert nmat == 0
    mesh = {}
    for m in range(nmesh):
        n, = struct.unpack_from("<i", B, p); p += 4
        ents = []
        for _ in range(n):
            t, p = fname(p); g = B[p:p+16]; p += 16; t2, p = fname(p); ents.append((t, g))
        vf, p = fname(p); mesh[vf] = ents
    map_id = B[p:p+16]; p += 16
    friendly, p = read_fstring(B, p)
    base_id = B[p:p+16]; p += 16
    statics = []
    for arr, extra in (("switch", 24), ("mask", 36), ("normal", 21), ("terrain", 24)):
        c, = struct.unpack_from("<i", B, p); p += 4
        for _ in range(c):
            n, p = fname(p); statics.append((arr, n, B[p:p+extra])); p += extra
    sets = {}
    for label in ("vector", "scalar", "tex2d", "texcube"):
        c, = struct.unpack_from("<i", B, p); p += 4
        lst = []
        for i in range(c):
            e, p = expr(p); lst.append(e)
        sets[label] = lst
    return {"mesh": mesh, "map_id": map_id, "friendly": friendly, "base_id": base_id, "statics": statics, "uniform": sets, "end": p}
