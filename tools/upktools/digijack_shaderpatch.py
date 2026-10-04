"""
Patch BL2's compiled Master_Player pixel shaders into TPS's Digi-Jack look.

Why: TPS's M_DigiJack_Master is Master_Player plus two things, both of which
live in pixel-shader code we cannot port as compiled TPS shaders (their
FShader serialization differs from BL2's). Disassembling both games' base
pass pixel shaders (D3D9 SM3, same HLSL compiler build) shows the additions:

  holes  : opacity *= saturate(40 * LUT(uv0 + panA).g * LUT(uv0 + panB).g + 0.075)
           where LUT is the FastTravel_Enter_LUT block-noise texture that
           Master_Player already samples for its digistruct-in mask. The body
           is TwoSided, so the cut-out chunks show the glowing back faces.
  glow   : emissive += DigiJack_Color * scanlines(world-projected, scrolled)
           * lerp(|sin 17.7t|, |sin 8.3t|, |sin(per-object phase)|)
           * (1 - N.V)^4             ; back faces (N.V < 0) glow fully.

Everything else in the shader is Master_Player's own. The patch works on the
disassembly text (D3DXDisassembleShader -> edit -> D3DXAssembleShader gives
back byte-identical code for all 66 unpatched shaders), keeps every existing
register binding untouched so the serialized parameter tails stay valid, and
only re-purposes uniform-expression slots that Digi-Jack does not need:

  scalar slot 10 (was p_ColorStructEnable) -> p_HoleScale (default 40)
  scalar slot 11 (was p_HighlightsIntensity) -> periodic(Time * 0.05), the
                  hole scroll; every masked shader binds this register
  scalar slot 13 (was p_PatternRotation) -> p_HighlightsIntensity (moved)
  scalar slot 14/15 -> |sin(8.30476 t)| / |sin(17.7209 t)|
  scalar slot 16 -> Time, 17 -> free, 18 -> free, 19 -> p_GlowIntensity
  vector slot 17/18 (pattern scale/channel) -> scanline panners
  texture slot 5 (p_Pattern) -> GrainyScanLines
The pattern and decal layers are deleted from the base pass (their slots are
what got re-used); p_ColorStructEnable is treated as 0 everywhere.
"""
import re

MASK_TEMPS = ("r20", "r21", "r22", "r23")
GLOW_TEMPS = ("r20", "r21", "r22", "r23", "r24", "r25", "r26", "r27")
HOLE_BIAS = 0.075

# Hole sampling. TPS samples the LUT bilinearly with automatic mips, and so
# do we (HOLE_GRID = None). The low hole density seen at first was the
# texture streamer leaving the LUT at its 64x64 in-package mip; simulated
# against the real texture, bilinear sampling of that mip gives ~3% holes,
# the 128x128 mip ~11-23%, which is TPS's density; so the mod forces the
# texture's mips resident instead. HOLE_GRID = N point-samples on an N grid
# at mip HOLE_LOD (texldl): crisp square blocks, tested and judged too blocky.
HOLE_GRID = None
HOLE_LOD = 1.0
OUTLINE_FLAT_DEPTH = True
DEFS = [
    f"def c200, {HOLE_BIAS}, {HOLE_GRID or 1.0}, {1.0 / (HOLE_GRID or 1.0):.9g}, 0.5",
    "def c201, 0.001, 0.132527575, 0.5, 6.28318548",
    "def c202, -3.14159274, -9.99999997e-007, 1, 0",
    f"def c203, {HOLE_LOD}, 0.002, 0.008, 0.0005",
]


class PatchError(Exception):
    pass


def split_asm(txt):
    """-> (header comment lines, body lines[stripped, no blanks/comments])"""
    lines = txt.splitlines()
    start = next(i for i, l in enumerate(lines) if l.strip().startswith(("ps_3_0", "vs_3_0")))
    header = lines[:start]
    body = [l.strip() for l in lines[start:] if l.strip() and not l.strip().startswith("//")]
    return header, body


def registers(header):
    """Registers table of the disassembly: name -> 'cNN' / 'sN'."""
    regs = {}
    for l in header:
        m = re.match(r"//\s+(\S+)\s+([cs]\d+)\s+\d+\s*$", l)
        if m:
            regs[m.group(1)] = m.group(2)
    return regs


def _find_mask(body, regs):
    cS = regs.get("UniformPixelScalars_2")
    if cS is None:
        raise PatchError("no UniformPixelScalars_2 binding")
    for i in range(len(body) - 3):
        m0 = re.fullmatch(r"mad_sat (r\d+\.[xyzw]), (r\d+)\.x, (\S+), (\S+)", body[i])
        if not m0:
            continue
        D, N = m0.group(1), m0.group(2)
        m1 = re.fullmatch(rf"mad (r\d+\.[xyzw]), {cS}\.y, -{re.escape(D)}, (\S+)", body[i + 1])
        if not m1:
            continue
        M = m1.group(1)
        m2 = re.fullmatch(rf"add (r\d+\.[xyzw]), -{re.escape(M)}, (\S+)", body[i + 2])
        m3 = re.fullmatch(rf"mad (r\d+\.[xyzw]), {cS}\.z, (r\d+\.[xyzw]), {re.escape(M)}", body[i + 3])
        if not (m2 and m3) or m2.group(1) != m3.group(2):
            raise PatchError(f"mask sequence shape mismatch at {i}: {body[i:i + 4]}")
        W2 = m3.group(1)
        for j in range(i - 1, max(-1, i - 12), -1):
            mt = re.fullmatch(rf"texld {N}, (v\d+), (s\d+)", body[j])
            if mt:
                return i, D, M, W2, mt.group(1), mt.group(2), cS
        raise PatchError(f"no LUT texld feeding {N} before {i}")
    raise PatchError("mask sequence not found")


def _snap_and_sample(dst, sLUT):
    """r20.xy = scrolled uv -> snapped to texel centres of the HOLE_GRID, then
    sampled at HOLE_LOD (r23 = c200 staged, r23 is free in all masked shaders)."""
    return [
        "mul r20, r20, r23.y",          # (Nu, Nv, Nu, Nv)
        "frc r20.zw, r20",              # zw = frac
        "add r20.xy, r20, -r20.zwzw",   # floor
        "add r20.xy, r20, r23.w",       # + 0.5
        "mul r20.xy, r20, r23.z",       # / N
        "mov r20.w, c203.x",            # explicit mip for texldl
        f"texldl {dst}, r20, {sLUT}",
    ]


def _hole_lines(vUV, sLUT, cS, M, W2):
    if HOLE_GRID is None:
        sample_a = [f"texld r21, r20, {sLUT}"]
        sample_b = [f"texld r22, r20, {sLUT}"]
    else:
        sample_a, sample_b = _snap_and_sample("r21", sLUT), _snap_and_sample("r22", sLUT)
    return [
        "mov r23, c200",
        f"mov r20, {vUV}.xyxy",
        f"add r20.x, r20.x, {cS}.w",            # A: uv + (t, 0)
        *sample_a,
        f"mov r20, {vUV}.xyxy",
        f"add r20.y, r20.y, {cS}.w",            # B: uv + (0, t)
        *sample_b,
        "mul r20.x, r21.y, r22.y",
        f"mad_sat r20.x, r20.x, {cS}.z, r23.x",  # scale (slot 10), bias
        f"mul {W2}, {M}, r20.x",
    ]


def _check_temps(body, temps):
    for l in body:
        for t in temps:
            if re.search(rf"\b{t}\b", l):
                raise PatchError(f"temp {t} already used: {l}")
    for l in body:
        if re.search(r"\bc20[0123]\b", l):
            raise PatchError(f"def register in use: {l}")


def _insert_defs(body, defs):
    # after the version token and existing defs
    k = 1
    while k < len(body) and body[k].startswith("def "):
        k += 1
    return body[:k] + defs + body[k:]


def _move_highlights(body, cS, regs, required):
    """p_HighlightsIntensity moves from scalar slot 11 (cS.w) to slot 13 (S3.y)."""
    n = 0
    for k, l in enumerate(body):
        m = re.fullmatch(rf"mul_sat (\S+), (\S+), {cS}\.w", l)
        if m:
            cS3 = regs.get("UniformPixelScalars_3")
            if cS3 is None:
                raise PatchError("highlights used but UniformPixelScalars_3 not bound")
            body[k] = f"mul_sat {m.group(1)}, {m.group(2)}, {cS3}.y"
            n += 1
    if required and n != 1:
        raise PatchError(f"highlights use count {n}")
    return body


def patch_mask_only(txt):
    """Depth/shadow/light/... pixel shaders: add the hole term to the opacity mask."""
    header, body = split_asm(txt)
    regs = registers(header)
    _check_temps(body, MASK_TEMPS)
    i, D, M, W2, vUV, sLUT, cS = _find_mask(body, regs)
    body = body[:i + 2] + _hole_lines(vUV, sLUT, cS, M, W2) + body[i + 4:]
    body = _move_highlights(body, cS, regs, required=False)
    body = _zero_colorstruct(body, cS, required=False)
    body = _insert_defs(body, [DEFS[0], DEFS[3]])
    _report_leftovers(body, cS, regs)
    return "\n".join(body) + "\n"


def _report_leftovers(body, cS, regs):
    """Any other reader of the re-purposed slots would now see hole data."""
    for l in body:
        if l.startswith(("mov r20", "add r20", "mad_sat r20")):
            continue
        if re.search(rf"\b{cS}\.[xyzw]*[zw]\b", l):
            raise PatchError(f"leftover use of re-purposed scalar slot: {l}")


def _zero_colorstruct(body, cS, required):
    """p_ColorStructEnable := 0.  mad X.xyz, CS, A, B -> mov X.xyz, B ;
    mad X, CS, -X, X -> dropped."""
    out, n3, n4 = [], 0, 0
    for l in body:
        m3 = re.fullmatch(rf"mad (r\d+\.xyz), {cS}\.z, (\S+), (\S+)", l)
        m4 = re.fullmatch(rf"mad (r\d+)\.(\w+), {cS}\.z, -(r\d+), (r\d+)", l)
        if m4 and m4.group(1) == m4.group(3) == m4.group(4):
            n4 += 1
            continue
        if m3:
            out.append(f"mov {m3.group(1)}, {m3.group(3)}")
            n3 += 1
            continue
        out.append(l)
    if required and (n3, n4) != (1, 1):
        raise PatchError(f"ColorStruct patch counts {n3},{n4}")
    return out


def _swz_for_mask(mask):
    """Swizzle that feeds r23.xyz into a write mask like 'xzw' -> 'xyyz'."""
    out, k = [], 0
    for c in "xyzw":
        if c in mask:
            out.append("xyz"[k])
            k += 1
        else:
            out.append("x")
    return "".join(out)


def patch_basepass(txt):
    header, body = split_asm(txt)
    regs = registers(header)
    _check_temps(body, GLOW_TEMPS)
    cS = regs["UniformPixelScalars_2"]
    cS3 = regs["UniformPixelScalars_3"]
    cS4 = regs["UniformPixelScalars_4"]
    cV4, cV17, cV18 = regs["UniformPixelVector_4"], regs["UniformPixelVector_17"], regs["UniformPixelVector_18"]
    cCam, cObj = regs["CameraWorldPos"], regs["ObjectWorldPositionAndRadius"]
    sNrm, sDif, sScan = regs["PixelUE_Texture2D_0"], regs["PixelUE_Texture2D_3"], regs["PixelUE_Texture2D_5"]
    sPat, sDec = regs["PixelUE_Texture2D_5"], regs["PixelUE_Texture2D_6"]

    # --- T1 holes
    i, D, M, W2, vUV, sLUT, _ = _find_mask(body, regs)
    body = body[:i + 2] + _hole_lines(vUV, sLUT, cS, M, W2) + body[i + 4:]

    # --- T2 highlights intensity moved from slot 11 to slot 13
    body = _move_highlights(body, cS, regs, required=True)

    # --- T3/T4 ColorStructEnable := 0
    body = _zero_colorstruct(body, cS, required=True)

    # --- T6 delete pattern + decal layers
    di = next((k for k, l in enumerate(body) if re.fullmatch(rf"texld r\d+, {vUV}, {sDif}", l)), None)
    if di is None:
        raise PatchError("diffuse sample not found")
    rDif = body[di].split()[1].rstrip(",")
    mm = re.fullmatch(rf"mul (r\d+)\.xyz, (r\d+), {rDif}", body[di + 1])
    if not mm or mm.group(1) != mm.group(2):
        raise PatchError(f"unexpected after diffuse: {body[di + 1]}")
    rT3 = mm.group(1)
    li = max(k for k in range(di) if body[k].startswith("lrp "))
    rTint = body[li].split()[1].rstrip(",").split(".")[0]
    block = body[li + 1:di]
    if len(block) != 23 or not any(f", {sPat}" in l for l in block) or not any(f", {sDec}" in l for l in block):
        raise PatchError(f"pattern/decal block unexpected ({len(block)} lines)")
    body = body[:li + 1] + [f"mov {rT3}.xyz, {rTint}"] + body[di:]

    # --- T7 declarations: full world position, camera vector
    have_cam = None
    used_v = set()
    for k, l in enumerate(body):
        m = re.fullmatch(r"dcl_texcoord4 (v\d+)\.zw", l)
        if m:
            body[k] = f"dcl_texcoord4 {m.group(1)}"
        m = re.fullmatch(r"dcl_texcoord3 (v\d+)(\.\w+)?", l)
        if m:
            have_cam = m.group(1)
        m = re.fullmatch(r"dcl_\w+ (v\d+)(\.\w+)?", l)
        if m:
            used_v.add(int(m.group(1)[1:]))
    vWP = next(re.fullmatch(r"dcl_texcoord4 (v\d+)", l).group(1) for l in body if re.fullmatch(r"dcl_texcoord4 v\d+", l))
    if have_cam is None:
        have_cam = f"v{max(used_v) + 1}"
        last_dcl = max(k for k, l in enumerate(body) if l.startswith("dcl_"))
        body.insert(last_dcl + 1, f"dcl_texcoord3 {have_cam}.xyz")
    vCam = have_cam

    # --- normal register: texld N-map at uv0, *2-1, nrm_pp
    rN = None
    for k, l in enumerate(body):
        m = re.fullmatch(rf"texld (r\d+), {vUV}, {sNrm}", l)
        if m:
            for j in range(k + 1, k + 4):
                mn = re.fullmatch(rf"nrm_pp (r\d+)\.xyz, {m.group(1)}", body[j])
                if mn:
                    rN = mn.group(1)
            break
    if rN is None:
        raise PatchError("normal register not found")

    # --- T5 glow, inserted after the digistruct colour multiply
    gi = None
    for k, l in enumerate(body):
        m = re.fullmatch(rf"mul (r\d+)\.(\w+), (r\d+)\.[xyzw], {cV4}(\.\w+)?", l)
        if m:
            gi, rE, mask = k, m.group(1), m.group(2)
            break
    if gi is None:
        raise PatchError("digistruct colour multiply not found")
    # SM3 allows one constant register per instruction: the def constants
    # are staged in r25..r27 first (r25 = c200, r26 = c201, r27 = c202).
    glow = [
        "mov r25, c203",
        "mov r26, c201",
        "mov r27, c202",
        f"add r24.xyz, {cCam}, {vWP}",            # world position
        "add r20.x, r24.y, r24.x",                # X + Y
        "mov r21, r27.w",
        "mul r21.x, r20.x, r25.y",                # (X+Y) * 0.002
        "mul r21.y, r24.z, r25.z",                # Z * 0.008
        "mov r22, r21",
        f"add r21.xy, r21, {cV17}",               # + scanline panner 1
        f"add r22.xy, r22, {cV18}",               # + scanline panner 2
        f"texld r21, r21, {sScan}",
        f"texld r22, r22, {sScan}",
        "mul r20.x, r21.y, r22.y",                # scan = A.g * B.g
        f"dp2add r20.y, {cObj}, r25.w, r27.w",    # per-object phase (ObjX+ObjY)*0.0005
        "frc r20.y, r20.y",
        "add r20.y, r20.y, r26.x",
        f"mul r20.y, r20.y, {cS4}.x",             # * Time
        "mad r20.y, r20.y, r26.y, r26.z",
        "frc r20.y, r20.y",
        "mad r20.y, r20.y, r26.w, r27.x",         # * 2pi - pi
        "sincos r21.y, r20.y",
        f"add r20.z, -{cS3}.w, {cS3}.z",          # |sin 8.3t| - |sin 17.7t|
        f"mad r20.y, r21_abs.y, r20.z, {cS3}.w",  # flicker
        "mad_sat r20.x, r20.y, r20.x, r20.x",     # scan * (1 + flicker)
        f"mul r23.xyz, r20.x, {cV4}",             # * DigiJack colour
        f"nrm r24.xyz, {vCam}",
        f"dp3 r20.w, {rN}, r24",                  # N.V
        "add r20.y, -r20.w, r27.z",
        "cmp r20.w, r20.w, r20_abs.y, r27.z",     # N.V >= 0 ? |1 - N.V| : 1
        "add r20.y, r20.w, r27.y",
        "mul r20.w, r20.w, r20.w",
        "mul r20.w, r20.w, r20.w",                # ^4
        "mul r23.xyz, r23, r20.w",
        "cmp r23.xyz, r20.y, r23, r27.w",
        f"mul r23.xyz, r23, {cS4}.w",             # * p_GlowIntensity
        f"add {rE}.{mask}, {rE}, r23.{_swz_for_mask(mask)}",
    ]
    body = body[:gi + 1] + glow + body[gi + 1:]

    # --- T8 edge-detection depth. BL2's outline post-process is a Sobel on
    # the depth the base pass encodes into alpha (EncodeFloatW); a chunk hole
    # exposes a back face ~30 cm behind the front, a >10% depth step, so every
    # hole got a black rim. Write the component's centre distance for every
    # pixel instead: no depth steps inside the clone, the silhouette against
    # the world still outlines.
    if OUTLINE_FLAT_DEPTH:
        cEnc = regs["EncodeFloatWScaleBias"]
        ei = next((k for k, l in enumerate(body) if re.fullmatch(rf"mad (r\d+)\.x, (r\d+)\.[xyzw], {cEnc}\.x, {cEnc}\.y", l)), None)
        if ei is None:
            raise PatchError("alpha depth encode not found")
        dst = body[ei].split()[1].rstrip(",")
        body[ei:ei + 1] = [
            f"mov r24, {cObj}",
            f"add r24.xyz, r24, -{cCam}",
            "dp3 r24.w, r24, r24",
            "rsq r24.w, r24.w",
            "rcp r24.w, r24.w",                   # |ObjectWorldPosition - CameraWorldPos|
            f"mad {dst}, r24.w, {cEnc}.x, {cEnc}.y",
        ]
    body = _insert_defs(body, DEFS)
    _report_leftovers(body, cS, regs)
    return "\n".join(body) + "\n"
