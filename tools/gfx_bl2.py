"""(Vendored 2026-10-12 from the Extra Skill Trees mod, Mods/ExtraSkillTrees/gfx_bl2.py, for tools/wilhelm_ui.py and
wilhelm_hud.py: split / join / subset / image_def and the tag helpers. `describe` here reads a movie file.)

Convert a Borderlands 3 Scaleform movie into one Borderlands 2's GFx plays (docs/bl3-skill-screen.md).

    python gfx_bl2.py describe <movie>        labels and named children of every sprite (movie = path under UI/,
                                              read from the BL3 paks through bl3build)

Pure Python (the standard library only), so the player-side build runs it inside BL2's SDK Python; preview() alone
needs PIL and is a dev tool.

BL3's UI movies (GFx 4, AS3, SWF 34) are art, timelines and instance names: their ActionScript is only stop() and
ExternalInterface notifications, and native code drives the clips. BL2's GFx (3.x, AS2, SWF 9) reads the same art
tags and the same GFx image tags (1009 external image, 1008 sub-image: byte-identical to TPS's UI_HUD.HUD). What
changes here:
  - the header: version 34 -> 9, zlib'd "CFX" as BL2's own movies; FileAttributes without the AS3 bit;
    GFxExporterInfo version 0x401 -> 0x36e, without GFx 4's trailing bytes;
  - DoABC, SymbolClass, DefineSceneAndFrameLabelData and Metadata go. SymbolClass's names become ExportAssets so
    AS2's attachMovie finds the symbols (linkage name = the class name without its package: "Row",
    "SkillButton_19");
  - PlaceObject3 loses SWF 11's visible and background fields and AS3's class name. A clip that the timeline
    shows or hides gets `name._visible = ...` in that frame's DoAction (AS2 has no placement-time visibility);
  - AS3 frame scripts become DoAction tags (stop / play / goto, from frame_scripts.json);
  - text fields name their font by class ($OakTitle: SWF 10's HasFontClass, which GFx 3 cannot read): each gets a
    FontID. With BL3's font library given (bl3_fonts: UI/_Shared/Fonts/fonts-en, whose DefineFont3 tags export
    $OakTitle = Countach Italic and $OakBody = Posterama Text) the font is embedded under that id and named
    OakTitle / OakBody (FACES, for htmlText face=; not italic or bold in its flags, the outlines carry the style, so a
    plain face= lookup finds it); else BL2's look-alike is imported from its gfxfontlib ($WillowCompact /
    $WillowBody, as BL2's status menu imports them);
  - ImportAssets2 tags that import nothing (AS3's font and symbol imports) go;
  - the sub-images are cut from BL3's 4096 BC7 atlases and repacked into pages of their own, which the builder
    stores as BL2 textures (the movie finds a texture by the page's file name, "<name>.tga").
"""
import math
import struct
import sys
import zlib

BL2_SWF_VERSION = 9
BL2_EXPORTER_VERSION = 0x036E
# BL2's status menu blends in linear light (measured 2026-09-28 with swatches: 25% white over black came out ~148, not
# 64; 75% black over grey 128 came out ~60, not 32), though its movie player's bEnableGammaCorrection is off and it
# has no render texture. BL3's art assumes Flash's gamma-space blend, so its dark translucent fills look thin and its
# glows spread. Each translucent colour's alpha is changed so the linear blend lands where the gamma blend would over
# a backdrop of BACKDROP brightness: exact for black over anything (a' = 1 - (1 - a)^2.2), approximate otherwise.
GAMMA = 2.2
BACKDROP = 0.25
AS3_ONLY = {82, 76, 86, 77}                      # DoABC, SymbolClass, DefineSceneAndFrameLabelData, Metadata
FONTLIB = "../gfxfontlib.swf"
FONTS = {"$OakTitle": "$WillowCompact", "$OakBody": "$WillowBody"}
FACES = {"$OakTitle": "OakTitle", "$OakBody": "OakBody"}     # BL3's fonts embedded: their names in the movie
PAGE = 2048
MARGIN = 2                                        # pixels of the source atlas kept around each sub-image


# --- tags ---------------------------------------------------------------------------------------------------
def read_tags(b, pos=0, end=None):
    end = len(b) if end is None else end
    out = []
    while pos < end:
        (cl,) = struct.unpack_from("<H", b, pos)
        code, ln = cl >> 6, cl & 0x3F
        pos += 2
        if ln == 0x3F:
            (ln,) = struct.unpack_from("<I", b, pos)
            pos += 4
        out.append((code, bytes(b[pos:pos + ln])))
        pos += ln
        if code == 0:
            break
    return out


def tag(code, payload):
    if len(payload) < 0x3F:
        return struct.pack("<H", (code << 6) | len(payload)) + payload
    return struct.pack("<HI", (code << 6) | 0x3F, len(payload)) + payload


def split(data):
    """(version, header after the length field, top-level tags) of an uncompressed or zlib'd movie."""
    body = data[8:]
    if data[:3] in (b"CFX", b"CWS"):
        body = zlib.decompress(body)
    head = rect_end(body, 0) + 4
    return data[3], body[:head], read_tags(body, head)


def join(version, head, tags, compress=True):
    body = head + b"".join(tag(c, p) for c, p in tags)
    length = struct.pack("<I", 8 + len(body))
    if compress:
        return b"CFX" + bytes([version]) + length + zlib.compress(body, 9)
    return b"GFX" + bytes([version]) + length + body


def cstr(b, q):
    j = b.index(b"\0", q)
    return b[q:j].decode("latin-1"), j + 1


def pairs(p):
    """(id, name) records of ExportAssets / SymbolClass."""
    (n,) = struct.unpack_from("<H", p, 0)
    q, out = 2, []
    for _ in range(n):
        (cid,) = struct.unpack_from("<H", p, q)
        name, q = cstr(p, q + 2)
        out.append((cid, name))
    return out


def pairs_payload(items):
    return struct.pack("<H", len(items)) + b"".join(struct.pack("<H", c) + n.encode("latin-1") + b"\0" for c, n in items)


class BitWriter:
    def __init__(self):
        self.out, self.acc, self.n = bytearray(), 0, 0

    def u(self, v, n):
        for k in range(n - 1, -1, -1):
            self.acc = (self.acc << 1) | ((v >> k) & 1)
            self.n += 1
            if self.n == 8:
                self.out.append(self.acc)
                self.acc, self.n = 0, 0

    def s(self, v, n):
        self.u(v & ((1 << n) - 1), n)

    def bytes(self):
        if self.n:
            self.out.append(self.acc << (8 - self.n))
            self.acc, self.n = 0, 0
        return bytes(self.out)


def _sbits(*vals):
    return max(2, max(abs(v) for v in vals).bit_length() + 1)


def image_shape(shape_id, image_id, w, h):
    """A DefineShape (code 2) of the image's own size filled with it (a clipped bitmap fill, 20 twips a pixel): how
    an image placed straight on a timeline (PlaceObject3 HasImage, BL3's icon sprites) draws in BL2's GFx 3."""
    tw, th = w * 20, h * 20
    b = BitWriter()
    nb = _sbits(tw, th)
    b.u(nb, 5)
    for v in (0, tw, 0, th):
        b.s(v, nb)
    rect = b.bytes()
    m = BitWriter()                                   # the bitmap matrix: scale 20 (pixels -> twips), no translate
    m.u(1, 1)
    sb = _sbits(20 << 16)
    m.u(sb, 5)
    m.s(20 << 16, sb)
    m.s(20 << 16, sb)
    m.u(0, 1)                                         # no rotate
    m.u(0, 5)                                         # translate: 0 bits
    fills = bytes([1, 0x41]) + struct.pack("<H", image_id) + m.bytes() + bytes([0])   # 1 fill, 0 lines
    r = BitWriter()
    r.u(1, 4)                                         # NumFillBits 1
    r.u(0, 4)                                         # NumLineBits 0
    r.u(0, 1)                                         # style change: move to (0, 0), fill style 1
    r.u(0b00101, 5)
    mb = 2
    r.u(mb, 5)
    r.s(0, mb)
    r.s(0, mb)
    r.u(1, 1)
    eb = _sbits(tw, th)
    for dx, dy in ((tw, 0), (0, th), (-tw, 0), (0, -th)):
        r.u(1, 1)                                     # edge
        r.u(1, 1)                                     # straight
        r.u(eb - 2, 4)
        r.u(0, 1)                                     # not general: vertical or horizontal
        if dx:
            r.u(0, 1)
            r.s(dx, eb)
        else:
            r.u(1, 1)
            r.s(dy, eb)
    r.u(0, 6)                                         # end of shape
    return struct.pack("<H", shape_id) + rect + fills + r.bytes()


def bitmap_rect_shape(shape_id, image_id, w, h, m):
    """A DefineShape (code 2) of one bitmap-filled rectangle exactly the image's: the image (w x h pixels) drawn by
    the fill matrix m (matrix_read's tuple; no rotation)."""
    sx, sy, _, _, tx, ty = m
    x0, y0 = tx, ty
    x1, y1 = tx + round(w * sx / 65536), ty + round(h * sy / 65536)
    b = BitWriter()
    nb = _sbits(x0, x1, y0, y1)
    b.u(nb, 5)
    for v in (x0, x1, y0, y1):
        b.s(v, nb)
    rect = b.bytes()
    mw = BitWriter()
    mw.u(1, 1)
    sb = _sbits(sx, sy)
    mw.u(sb, 5)
    mw.s(sx, sb)
    mw.s(sy, sb)
    mw.u(0, 1)                                        # no rotate
    tb = _sbits(tx, ty)
    mw.u(tb, 5)
    mw.s(tx, tb)
    mw.s(ty, tb)
    fills = bytes([1, 0x41]) + struct.pack("<H", image_id) + mw.bytes() + bytes([0])   # 1 fill, 0 lines
    r = BitWriter()
    r.u(1, 4)                                         # NumFillBits 1
    r.u(0, 4)                                         # NumLineBits 0
    r.u(0, 1)                                         # style change: move to (x0, y0), fill style 1
    r.u(0b00101, 5)
    mb = _sbits(x0, y0)
    r.u(mb, 5)
    r.s(x0, mb)
    r.s(y0, mb)
    r.u(1, 1)
    eb = _sbits(x1 - x0, y1 - y0)
    for dx, dy in ((x1 - x0, 0), (0, y1 - y0), (x0 - x1, 0), (0, y0 - y1)):
        r.u(1, 1)                                     # edge
        r.u(1, 1)                                     # straight
        r.u(eb - 2, 4)
        r.u(0, 1)                                     # not general: vertical or horizontal
        if dx:
            r.u(0, 1)
            r.s(dx, eb)
        else:
            r.u(1, 1)
            r.s(dy, eb)
    r.u(0, 6)                                         # end of shape
    return struct.pack("<H", shape_id) + rect + fills + r.bytes()


def split_fills(data, sprite_id, shape_id, names):
    """The shape whose bitmap fills each draw one part (one rectangle per fill: the loadout's two columns) as one
    sprite per part, placed in sprite_id where the shape was (at that depth and the ones below it) under the given
    names, left to right; so a script can move the parts apart. Returns the movie (uncompressed)."""
    version, head, tags = split(data)
    sizes, ids, shape = {}, set(), None
    for c, p in tags:
        if c in DEF_CODES and len(p) >= 2:
            ids.add(struct.unpack_from("<H", p, 0)[0])
        if c == 1009:
            d = image_def(p)
            sizes[d[0]] = (d[3], d[4])
        elif c == 1008:
            cid, aid, x1, y1, x2, y2 = struct.unpack_from("<6H", p, 0)
            sizes[cid] = (x2 - x1, y2 - y1)
        elif c in (2, 22, 32, 83) and struct.unpack_from("<H", p, 0)[0] == shape_id:
            shape = (c, p)
    if shape is None:
        raise ValueError(f"shape {shape_id} not in the movie")
    fills = sorted(((bid, m) for bid, m in shape_bitmaps(*shape, matrices=True) if bid in sizes), key=lambda f: f[1][4])
    if len(fills) != len(names):
        raise ValueError(f"shape {shape_id} has {len(fills)} bitmap fill(s), {len(names)} name(s) given")
    next_id = max(ids) + 1
    defs, parts = [], []
    for (bid, m), name in zip(fills, names):
        sid, spr = next_id, next_id + 1
        next_id += 2
        defs.append((2, bitmap_rect_shape(sid, bid, *sizes[bid], m)))
        defs.append((39, struct.pack("<HH", spr, 1) + tag(26, bytes([0x06]) + struct.pack("<HH", 1, sid) + b"\x00")
                     + tag(1, b"") + tag(0, b"")))
        parts.append((spr, name))
    out, placed = [], False
    for c, p in tags:
        if c == 39 and struct.unpack_from("<H", p, 0)[0] == sprite_id:
            inner = []
            for ic, ip in read_tags(p, 4):
                char = None
                if ic in (26, 70) and ip[0] & 0x02 and not (ic == 70 and ip[1] & 0x08):
                    char = struct.unpack_from("<H", ip, 3 if ic == 26 else 4)[0]
                if char == shape_id:
                    depth = place_info(ic, ip)[0]
                    for k, (spr, name) in enumerate(parts):
                        inner.append((26, bytes([0x26]) + struct.pack("<HH", depth - k, spr) + b"\x00"
                                      + name.encode("latin-1") + b"\x00"))
                    placed = True
                else:
                    inner.append((ic, ip))
            p = p[:4] + b"".join(tag(ic, ip) for ic, ip in inner)
            out.extend(defs)
        out.append((c, p))
    if not placed:
        raise ValueError(f"shape {shape_id} is not placed in sprite {sprite_id}")
    return join(version, head, out, compress=False)


def wrap_placed_images(tags, next_id):
    """Every image a timeline places directly (PlaceObject3 with HasImage and HasCharacter, no class name) gets a
    shape (image_shape) right after its definition, and the placements name the shape, without HasImage. Returns
    (tags, next_id, how many)."""
    sizes = {}
    for c, p in tags:
        if c == 1009:
            d = image_def(p)
            sizes[d[0]] = (d[3], d[4])
        elif c == 1008:
            cid, aid, x1, y1, x2, y2 = struct.unpack_from("<6H", p, 0)
            sizes[cid] = (x2 - x1, y2 - y1)
    wrapper = {}

    def fix(ic, ip):
        nonlocal next_id
        if ic == 70 and ip[1] & 0x10 and ip[0] & 0x02 and not ip[1] & 0x08:
            cid = struct.unpack_from("<H", ip, 4)[0]
            if cid in sizes:
                if cid not in wrapper:
                    wrapper[cid] = next_id
                    next_id += 1
                return bytes([ip[0], ip[1] & ~0x10 & 0xFF]) + ip[2:4] + struct.pack("<H", wrapper[cid]) + ip[6:]
        return ip

    out = []
    for c, p in tags:
        if c == 39:
            sid, frames = struct.unpack_from("<HH", p, 0)
            inner = [(ic, fix(ic, ip)) for ic, ip in read_tags(p, 4)]
            p = struct.pack("<HH", sid, frames) + b"".join(tag(ic, ip) for ic, ip in inner)
        elif c == 70:
            p = fix(c, p)
        out.append((c, p))
    if not wrapper:
        return tags, next_id, 0
    final = []
    for c, p in out:
        final.append((c, p))
        if c in (1009, 1008):
            cid = struct.unpack_from("<H", p, 0)[0]
            if cid in wrapper:
                final.append((2, image_shape(wrapper[cid], cid, *sizes[cid])))
    return final, next_id, len(wrapper)


class Bits:
    def __init__(self, b, pos):
        self.b, self.pos, self.bit = b, pos, 0

    def u(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | ((self.b[self.pos] >> (7 - self.bit)) & 1)
            self.bit += 1
            if self.bit == 8:
                self.bit, self.pos = 0, self.pos + 1
        return v

    def end(self):
        return self.pos + (1 if self.bit else 0)


def rect_end(b, pos):
    r = Bits(b, pos)
    n = r.u(5)
    r.u(4 * n)
    return r.end()


def matrix_end(b, pos):
    r = Bits(b, pos)
    for _ in range(2):
        if r.u(1):
            n = r.u(5)
            r.u(2 * n)
    n = r.u(5)
    r.u(2 * n)
    return r.end()


def cxform_end(b, pos):
    r = Bits(b, pos)
    has_add, has_mult = r.u(1), r.u(1)
    n = r.u(4)
    r.u(n * 4 * (has_add + has_mult))
    return r.end()


# --- placements ---------------------------------------------------------------------------------------------
def place_info(code, p):
    """(depth, is_move, instance name or None, visible or None) of a PlaceObject2/3."""
    f1 = p[0]
    f2 = p[1] if code == 70 else 0
    q = 2 if code == 70 else 1
    (depth,) = struct.unpack_from("<H", p, q)
    q += 2
    if code == 70 and f2 & 0x08:
        _, q = cstr(p, q)
    if f1 & 0x02:
        q += 2
    if f1 & 0x04:
        q = matrix_end(p, q)
    if f1 & 0x08:
        q = cxform_end(p, q)
    if f1 & 0x10:
        q += 2
    name = cstr(p, q)[0] if f1 & 0x20 else None
    visible = None
    if code == 70 and f2 & 0x20:
        visible = p[len(p) - 1 - (4 if f2 & 0x40 else 0)] != 0
    return depth, bool(f1 & 0x01), name, visible


def fix_place3(p):
    """PlaceObject3 without SWF 11's visible/background fields and AS3's class name."""
    f1, f2 = p[0], p[1]
    if f1 & 0x80:
        raise ValueError("PlaceObject3 with clip actions: not an AS3 movie?")
    q = 4
    cls_end = cstr(p, q)[1] if f2 & 0x08 else q
    end = len(p) - (4 if f2 & 0x40 else 0) - (1 if f2 & 0x20 else 0)
    return bytes([f1, f2 & ~0x78 & 0xFF]) + p[2:4] + p[cls_end:end]


# --- AS2 actions --------------------------------------------------------------------------------------------
def push(*items):
    body = b""
    for v in items:
        if isinstance(v, bool):
            body += b"\x05" + bytes([int(v)])
        else:
            body += b"\x00" + str(v).encode("latin-1") + b"\0"
    return b"\x96" + struct.pack("<H", len(body)) + body


def actions(ops):
    out = b""
    for op in ops:
        kind = op[0]
        if kind == "stop":
            out += b"\x07"
        elif kind == "play":
            out += b"\x06"
        elif kind in ("gotoAndStop", "gotoAndPlay"):
            arg = op[1]
            if isinstance(arg, int):
                out += b"\x81" + struct.pack("<HH", 2, arg - 1)          # AS3 frame numbers are 1-based
            else:
                s = str(arg).encode("latin-1") + b"\0"
                out += b"\x8c" + struct.pack("<H", len(s)) + s
            out += b"\x07" if kind == "gotoAndStop" else b"\x06"
        elif kind == "_visible":
            out += push(op[1]) + b"\x1c" + push("_visible", bool(op[2])) + b"\x4f"   # GetVariable, SetMember
    return out + b"\x00"


def timeline(tags, scripts, stats, library=False):
    """A timeline's tags with the clips' visibility and the frame scripts as DoAction before each ShowFrame.

    BL3's PlaceObject3 records carry a clip's visibility on every keyframe; AS2 has none, so each keyframe that
    carries one gets `name._visible = ...` for every clip whose visibility the timeline changes (the whole state, not
    the change: gotoAndStop jumps between keyframes, and a change-only action left the focused button's glow on when
    it went back to available, 2026-09-28); a clip that keeps one visibility throughout gets it on the first frame
    only, so a script may show it (the button's Equip prompts, hidden in BL3's data and shown by code: the focused
    frame's action hid them again, 2026-10-02). A library movie (library=True: our loadMovie'd panel and card) keeps
    nothing on its root timeline: BL3 places its symbols there as authored, which drew a second card under the
    attached one."""
    groups, cur = [], []
    for code, p in tags:
        if code == 1:
            groups.append((cur, True))
            cur = []
        else:
            cur.append((code, p))
    if cur:
        groups.append((cur, False))
    names, shown, vis_names, states = {}, {}, set(), []
    for group, _ in groups:
        key = False
        for code, p in group:
            if code in (26, 70):
                depth, move, name, visible = place_info(code, p)
                if name:
                    names[depth] = name
                elif not move:
                    names.pop(depth, None)
                if not move:
                    shown[depth] = True
                if visible is not None:
                    shown[depth] = visible
                    key = True
                    if names.get(depth):
                        vis_names.add(names[depth])
                    else:
                        stats["unnamed visibility changes"] = stats.get("unnamed visibility changes", 0) + 1
            elif code == 28:
                (depth,) = struct.unpack_from("<H", p, 0)
                names.pop(depth, None)
                shown.pop(depth, None)
        states.append((key, {names[d]: v for d, v in shown.items() if d in names}))
    varying = {n for n in vis_names if len({st[n] for _, st in states if n in st}) > 1}
    out = []
    for frame, ((group, show), (key, state)) in enumerate(zip(groups, states)):
        for code, p in group:
            if library and code in (26, 70, 28):
                continue
            out.append((code, fix_place3(p) if code == 70 else p))
        ops = []
        if (key or frame == 0) and not library:
            ops += [["_visible", n, state[n]] for n in sorted(vis_names)
                    if n in state and (frame == 0 or n in varying)]
        ops += [op for op in scripts.get(str(frame), []) if op[0] in ("stop", "play", "gotoAndStop", "gotoAndPlay")]
        if ops:
            end = out.pop() if out and out[-1][0] == 0 else None
            out.append((12, actions(ops)))
            if end is not None:
                out.append(end)
            stats["frame actions"] = stats.get("frame actions", 0) + 1
        if show:
            out.append((1, b""))
    return out


# --- text ---------------------------------------------------------------------------------------------------
def fix_edit_text(p, font_ids):
    """DefineEditText naming its font by class -> the same field with a FontID."""
    q = rect_end(p, 2)
    f1, f2 = p[q], p[q + 1]
    if not f2 & 0x80:
        return p
    if f1 & 0x01:
        raise ValueError("DefineEditText with both a font id and a font class")
    cls, after = cstr(p, q + 2)
    return p[:q] + bytes([f1 | 0x01, f2 & 0x7F]) + struct.pack("<H", font_ids[cls]) + p[after:]


def edit_text_class(p):
    q = rect_end(p, 2)
    f1, f2 = p[q], p[q + 1]
    if not f2 & 0x80:
        return None
    return cstr(p, q + 2 + (2 if f1 & 0x01 else 0))[0]


# --- BL2's linear blending ----------------------------------------------------------------------------------
def linear_alpha(r, g, b, a):
    """The alpha (0..255) that makes a linear-light blend of colour (r, g, b) at alpha a land where Flash's
    gamma-space blend would, over a backdrop of BACKDROP brightness (solved on the colour's brightest channel)."""
    if a in (0, 255):
        return a
    y = max(r, g, b) / 255.0                  # the brightest channel: what a saturated glow adds is its peak channel
    af = a / 255.0
    target = af * y + (1.0 - af) * BACKDROP
    yl, bl, tl = y ** GAMMA, BACKDROP ** GAMMA, target ** GAMMA
    if abs(yl - bl) < 1e-4:
        return a
    return max(0, min(255, round(255.0 * (tl - bl) / (yl - bl))))


_LUT = None


def linear_alpha_lut() -> bytes:
    """The corrected alpha of a pixel for every (brightest channel, alpha): index max(r, g, b) * 256 + a. Pure
    Python (the player-side build has no numpy), in numpy's order of operations, so the pages come out as the
    first builds' numpy pass made them."""
    global _LUT
    if _LUT is None:
        out = bytearray(65536)
        bl = BACKDROP ** GAMMA
        for m in range(256):
            y = m / 255.0
            yl = y ** GAMMA
            den = yl - bl
            for a in range(256):
                if a in (0, 255):
                    out[m * 256 + a] = a
                    continue
                af = a / 255.0
                target = af * y + (1.0 - af) * BACKDROP
                v = ((target ** GAMMA - bl) / den) if abs(den) >= 1e-4 else af
                out[m * 256 + a] = max(0, min(255, round(v * 255.0)))
        _LUT = bytes(out)
    return _LUT


def linear_alpha_rgba(px: bytearray) -> None:
    """linear_alpha_lut over RGBA pixels, in place."""
    lut = linear_alpha_lut()
    for i in range(3, len(px), 4):
        a = px[i]
        if a and a != 255:
            m = px[i - 3]
            if px[i - 2] > m:
                m = px[i - 2]
            if px[i - 1] > m:
                m = px[i - 1]
            px[i] = lut[(m << 8) | a]


def shape_alpha_offsets(code, p):
    """Offsets of every RGBA colour's alpha byte in a DefineShape3/4: solid fills, gradient stops and line colours,
    in the initial style arrays and in the shape records' new-style arrays."""
    offs = []
    q = rect_end(p, 2)
    if code == 83:
        q = rect_end(p, q) + 1                       # EdgeBounds, flags

    def fills(q):
        n = p[q]
        q += 1
        if n == 0xFF:
            n = struct.unpack_from("<H", p, q)[0]
            q += 2
        for _ in range(n):
            q = fill(q)
        return q

    def fill(q):
        t = p[q]
        q += 1
        if t == 0x00:
            offs.append(q + 3)
            return q + 4
        if t in (0x10, 0x12, 0x13):
            q = matrix_end(p, q)
            k = p[q] & 0x0F
            q += 1
            for _ in range(k):
                offs.append(q + 4)
                q += 5
            return q + (2 if t == 0x13 else 0)
        if 0x40 <= t <= 0x43:
            return matrix_end(p, q + 2)
        raise ValueError(f"fill style {t:#x}")

    def lines(q):
        n = p[q]
        q += 1
        if n == 0xFF:
            n = struct.unpack_from("<H", p, q)[0]
            q += 2
        for _ in range(n):
            q += 2                                     # width
            if code == 83:
                f1 = p[q]
                q += 2
                if (f1 >> 4) & 3 == 2:
                    q += 2                             # miter limit
                if f1 & 0x08:
                    q = fill(q)
                    continue
            offs.append(q + 3)
            q += 4
        return q

    q = lines(fills(q))
    r = Bits(p, q)
    nfill, nline = r.u(4), r.u(4)
    while True:
        if r.u(1) == 0:
            flags = r.u(5)
            if flags == 0:
                break
            if flags & 0x01:
                n = r.u(5)
                r.u(2 * n)
            if flags & 0x02:
                r.u(nfill)
            if flags & 0x04:
                r.u(nfill)
            if flags & 0x08:
                r.u(nline)
            if flags & 0x10:
                q = lines(fills(r.end()))
                r = Bits(p, q)
                nfill, nline = r.u(4), r.u(4)
        else:
            straight = r.u(1)
            n = r.u(4) + 2
            if straight:
                if r.u(1):
                    r.u(2 * n)
                else:
                    r.u(1)
                    r.u(n)
            else:
                r.u(4 * n)
    return offs


def linear_alpha_shape(code, p, stats):
    if code not in (32, 83):
        return p
    b = bytearray(p)
    for off in shape_alpha_offsets(code, p):
        a = b[off]
        na = linear_alpha(b[off - 3], b[off - 2], b[off - 1], a)
        if na != a:
            b[off] = na
            stats["shape colours corrected"] = stats.get("shape colours corrected", 0) + 1
    return bytes(b)


# --- images -------------------------------------------------------------------------------------------------
def image_def(p):
    """(id, atlas flag, format, width, height, export name, file name) of a 1009 tag."""
    cid, flag, fmt, w, h = struct.unpack_from("<5H", p, 0)
    q = 10
    n = p[q]
    export = p[q + 1:q + 1 + n].decode("latin-1")
    q += 1 + n
    n = p[q]
    return cid, flag, fmt, w, h, export, p[q + 1:q + 1 + n].decode("latin-1")


def image_def_payload(cid, w, h, file_name):
    f = file_name.encode("latin-1")
    return struct.pack("<5H", cid, 9, 13, w, h) + b"\x00" + bytes([len(f)]) + f + b"\x00"


def pack(boxes, limit):
    """Shelf-pack (key, w, h) boxes into pages of at most limit x limit, on a 4-pixel grid.
    Returns ({key: (page, x, y)}, [(page width, page height)])."""
    up = lambda v: (v + 3) // 4 * 4  # noqa: E731
    pages, place = [], {}
    for key, w, h in sorted(boxes, key=lambda b: (-b[2], -b[1])):
        w4, h4 = up(w), up(h)
        for pi, pg in enumerate(pages + [None]):
            if pg is None:
                pg = {"shelves": [], "height": 0}
                pages.append(pg)
            spot = None
            for s in pg["shelves"]:
                if s["h"] >= h4 and s["x"] + w4 <= limit:
                    spot = (s["x"], s["y"])
                    s["x"] += w4
                    break
            if spot is None and pg["height"] + h4 <= limit:
                pg["shelves"].append({"y": pg["height"], "h": h4, "x": w4})
                spot = (0, pg["height"])
                pg["height"] += h4
            if spot is not None:
                place[key] = (pi, *spot)
                break
    sizes = []
    for pi, pg in enumerate(pages):
        wmax = max(s["x"] for s in pg["shelves"])
        pw = ph = 4
        while pw < wmax:
            pw *= 2
        while ph < pg["height"]:
            ph *= 2
        sizes.append((pw, ph))
    return place, sizes


# --- the conversion -----------------------------------------------------------------------------------------
def font_library(data):
    """BL3's font library movie -> {export name ($OakTitle ...): [(tag code, payload)]}: each font's DefineFont3 and
    the tags that annotate it (DefineFontAlignZones, DefineFontName)."""
    _, _, tags = split(data)
    names = {}
    for c, p in tags:
        if c in (56, 76):
            names.update(dict(pairs(p)))
    out = {}
    for c, p in tags:
        if c in (75, 73, 88):
            fid = struct.unpack_from("<H", p, 0)[0]
            if fid in names:
                out.setdefault(names[fid], []).append((c, p))
    return out


def embed_font(font_tags, new_id, face, thin=0):
    """A font's tags under a new id; its DefineFont3 named `face`, its italic and bold flags cleared, its glyphs
    thinned by `thin` units (THIN)."""
    out = []
    for c, p in font_tags:
        p = struct.pack("<H", new_id) + p[2:]
        if c == 75:
            flags, lang, n = p[2], p[3], p[4]
            nm = face.encode("latin-1") + b"\x00"
            p = p[:2] + bytes([flags & ~0x03 & 0xFF, lang, len(nm)]) + nm + p[5 + n:]
            if thin:
                p = thin_font3(p, thin)
        out.append((c, p))
    return out


# --- thinner glyphs -----------------------------------------------------------------------------------------
# BL2's menu blends in linear light, which brightens the antialiased edge pixels of light text on a dark ground:
# BL3's body text, blended that way, gains half a pixel of apparent stroke width, and ours measured 2.40 px stems
# against BL3's 1.95 on the same words (user's screenshots, 2026-10-02; GFx 3.3 has no TextField thickness). So the
# body font's outlines are moved inward by THIN font units (20480 to the em; at the card's ~19.3 px em, 280 is
# 0.26 px a side, which simulated to 1.89 px). These fonts fill on the left of travel (fill style 0, outer contours
# positive, holes negative), so every point moves to the left of its two edges, at their miter; holes grow.
THIN = {}            # {"$OakBody": 280} under BL2's linear blending; off while Flash's blending is tried (bl3ui blend)
MITER = 2.5


class _BitReader:
    def __init__(self, b):
        self.b, self.bit = b, 0

    def ub(self, n):
        v = 0
        for _ in range(n):
            v = (v << 1) | ((self.b[self.bit >> 3] >> (7 - (self.bit & 7))) & 1)
            self.bit += 1
        return v

    def sb(self, n):
        v = self.ub(n)
        return v - (1 << n) if n and v & (1 << (n - 1)) else v


class _BitWriter:
    def __init__(self):
        self.out, self.acc, self.n = bytearray(), 0, 0

    def ub(self, v, n):
        for k in range(n - 1, -1, -1):
            self.acc = (self.acc << 1) | ((v >> k) & 1)
            self.n += 1
            if self.n == 8:
                self.out.append(self.acc)
                self.acc = self.n = 0

    def sb(self, v, n):
        self.ub(v & ((1 << n) - 1), n)

    def done(self):
        if self.n:
            self.out.append(self.acc << (8 - self.n))
        return bytes(self.out)


def _nbits(*vals):
    n = 1
    for v in vals:
        while not -(1 << (n - 1)) <= v < (1 << (n - 1)):
            n += 1
    return n


def glyph_contours(b):
    """A glyph's SHAPE -> [{"fill0", "fill1", "start": (x, y), "segs": [("L", end) | ("Q", control, end)]}]."""
    r = _BitReader(b)
    nfill, nline = r.ub(4), r.ub(4)
    x = y = fill0 = fill1 = 0
    contours, cur = [], None
    while True:
        if r.ub(1) == 0:
            new, ls, f1, f0, mv = (r.ub(1) for _ in range(5))
            if not (new or ls or f1 or f0 or mv):
                break
            if new:
                raise ValueError("a glyph with new styles")
            if mv:
                n = r.ub(5)
                x, y = r.sb(n), r.sb(n)
            if f0:
                fill0 = r.ub(nfill)
            if f1:
                fill1 = r.ub(nfill)
            if ls:
                r.ub(nline)
            if mv or cur is None:
                cur = {"fill0": fill0, "fill1": fill1, "start": (x, y), "segs": []}
                contours.append(cur)
            else:
                cur["fill0"], cur["fill1"] = fill0, fill1
        elif r.ub(1):
            n = r.ub(4) + 2
            if r.ub(1):
                dx, dy = r.sb(n), r.sb(n)
            elif r.ub(1):
                dx, dy = 0, r.sb(n)
            else:
                dx, dy = r.sb(n), 0
            x, y = x + dx, y + dy
            cur["segs"].append(("L", (x, y)))
        else:
            n = r.ub(4) + 2
            cdx, cdy, adx, ady = (r.sb(n) for _ in range(4))
            cx, cy = x + cdx, y + cdy
            x, y = cx + adx, cy + ady
            cur["segs"].append(("Q", (cx, cy), (x, y)))
    return [c for c in contours if c["segs"]]


def glyph_shape(contours):
    """[contour] -> a glyph's SHAPE (one fill bit, no lines; fill styles written where they change)."""
    w = _BitWriter()
    w.ub(1, 4)
    w.ub(0, 4)
    x = y = 0
    fill0 = fill1 = None
    for c in contours:
        f0, f1 = min(1, c["fill0"]), min(1, c["fill1"])
        set0, set1 = f0 != fill0, f1 != fill1
        sx, sy = c["start"]
        n = _nbits(sx, sy)
        w.ub(0, 1)
        for flag in (0, 0, int(set1), int(set0), 1):          # new styles, line, fill 1, fill 0, move
            w.ub(flag, 1)
        w.ub(n, 5)
        w.sb(sx, n)
        w.sb(sy, n)
        if set0:
            w.ub(f0, 1)
        if set1:
            w.ub(f1, 1)
        fill0, fill1 = f0, f1
        x, y = sx, sy
        for seg in c["segs"]:
            if seg[0] == "L":
                dx, dy = seg[1][0] - x, seg[1][1] - y
                if dx or dy:
                    n = max(2, _nbits(dx, dy))
                    w.ub(0b11, 2)
                    w.ub(n - 2, 4)
                    if dx and dy:
                        w.ub(1, 1)
                        w.sb(dx, n)
                        w.sb(dy, n)
                    elif dx:
                        w.ub(0b00, 2)
                        w.sb(dx, n)
                    else:
                        w.ub(0b01, 2)
                        w.sb(dy, n)
                x, y = seg[1]
            else:
                (cx, cy), (ex, ey) = seg[1], seg[2]
                vals = (cx - x, cy - y, ex - cx, ey - cy)
                n = max(2, _nbits(*vals))
                w.ub(0b10, 2)
                w.ub(n - 2, 4)
                for v in vals:
                    w.sb(v, n)
                x, y = ex, ey
    w.ub(0, 6)
    return w.done()


def _unit(dx, dy):
    length = math.hypot(dx, dy)
    return (dx / length, dy / length) if length else None


def thin_contour(c, d):
    """Every point of the contour (anchors and controls) moved d units to the left of travel, at its miter."""
    pts = [c["start"]]
    for seg in c["segs"]:
        pts.extend(seg[1:])
    closed = pts[-1] == pts[0]
    ring = pts[:-1] if closed else pts
    n = len(ring)
    if n < 3:
        return c
    moved = []
    for i, p in enumerate(ring):
        k = 1
        while k < n and ring[(i - k) % n] == p:
            k += 1
        a = ring[(i - k) % n]
        k = 1
        while k < n and ring[(i + k) % n] == p:
            k += 1
        b = ring[(i + k) % n]
        t_in, t_out = _unit(p[0] - a[0], p[1] - a[1]), _unit(b[0] - p[0], b[1] - p[1])
        m = t_in and t_out and _unit(-t_in[1] - t_out[1], t_in[0] + t_out[0])
        if not m:
            moved.append(p)
            continue
        scale = d / max(m[0] * -t_in[1] + m[1] * t_in[0], 1.0 / MITER)
        moved.append((round(p[0] + m[0] * scale), round(p[1] + m[1] * scale)))
    if closed:
        moved.append(moved[0])
    out = {"fill0": c["fill0"], "fill1": c["fill1"], "start": moved[0], "segs": []}
    q = 1
    for seg in c["segs"]:
        if seg[0] == "Q":
            out["segs"].append(("Q", moved[q], moved[q + 1]))
            q += 2
        else:
            out["segs"].append(("L", moved[q]))
            q += 1
    return out


def thin_font3(p, d):
    """A DefineFont3 payload with every glyph thinned by d units (its code table and layout kept as they are)."""
    flags, nl = p[2], p[4]
    q = 5 + nl
    n = struct.unpack_from("<H", p, q)[0]
    q += 2
    fmt, size = ("<I", 4) if flags & 0x08 else ("<H", 2)
    offs = [struct.unpack_from(fmt, p, q + k * size)[0] for k in range(n + 1)]
    glyphs = [p[q + offs[k]:q + offs[k + 1]] for k in range(n)]
    rest = p[q + offs[n]:]
    new = []
    for g in glyphs:
        contours = glyph_contours(g)
        new.append(glyph_shape([thin_contour(c, d) for c in contours]) if contours else g)
    wide = size * (n + 1) + sum(len(g) for g in new) > 0xFFFF
    fmt, size = ("<I", 4) if wide else ("<H", 2)
    table, pos = bytearray(), size * (n + 1)
    for g in new:
        table += struct.pack(fmt, pos)
        pos += len(g)
    table += struct.pack(fmt, pos)
    head = p[:2] + bytes([(flags | 0x08) if wide else (flags & ~0x08 & 0xFF)]) + p[3:q]
    return head + bytes(table) + b"".join(new) + rest


def convert(data, name, scripts, images, library=True, extra_fonts=(), bl3_fonts=None):
    """Returns (BL2 movie bytes, pages, exports, stats).
    extra_fonts:   font classes ($OakTitle ...) to have besides the ones the text fields need, for htmlText face= at
                   runtime (a BL2 font name is imported as it is)
    bl3_fonts:     BL3's font library (font_library): embed its fonts rather than import BL2's
    library:       True for a movie we only attach symbols from (its root timeline is emptied)
    name:          the movie's texture prefix (pages are "<name>_A<n>.tga")
    scripts:       {sprite id (str, "0" = root): {frame (str, 0-based): [op, ...]}} (frame_scripts.json)
    images:        the BL3 images by 1009 file name: images.size(file) -> (w, h), images.region(file, x1, y1, x2,
                   y2) -> RGBA rows of that box, already corrected for BL2's linear blending (bl3build.Images)
    pages:         [(texture name, width, height, RGBA bytes)]"""
    version, head, tags = split(data)
    stats = {"source version": version}
    ids = {struct.unpack_from("<H", p, 0)[0] for c, p in tags if c in (2, 22, 32, 83, 37, 39, 1008, 1009, 46, 84, 10, 48, 75, 11, 33, 34, 7)}
    next_id = max(ids | {0}) + 1
    tags, next_id, wrapped = wrap_placed_images(tags, next_id)
    if wrapped:
        stats["images placed as shapes"] = wrapped

    # sub-images and their atlases. A stand-alone image (1009 with flag 0: shapes fill with its id directly)
    # becomes a sub-image of the whole of itself, so every image ends up on a page.
    atlases = {}
    subs = []
    for c, p in tags:
        if c == 1009:
            d = image_def(p)
            atlases[d[0]] = d
            if d[1] == 0:
                subs.append((d[0], d[0], 0, 0, d[3], d[4]))
        elif c == 1008:
            subs.append(struct.unpack_from("<6H", p, 0))
    sizes_seen = {}
    boxes, cut = [], {}
    for cid, aid, x1, y1, x2, y2 in subs:
        if aid not in sizes_seen:
            w, h = images.size(atlases[aid][6])
            want = atlases[aid][3:5]         # a stand-alone image's texture may be padded past it (139x186 in 140x188)
            if (w, h) != want if atlases[aid][1] else (w < want[0] or h < want[1]):
                raise ValueError(f"image {atlases[aid][6]}: {w}x{h}, the movie expects {want}")
            sizes_seen[aid] = (w, h)
        aw, ah = sizes_seen[aid]
        bx1, by1 = max(0, x1 - MARGIN), max(0, y1 - MARGIN)
        bx2, by2 = min(aw, x2 + MARGIN), min(ah, y2 + MARGIN)
        cut[cid] = (aid, (bx1, by1, bx2, by2), (x1 - bx1, y1 - by1, x2 - x1, y2 - y1))
        boxes.append((cid, bx2 - bx1, by2 - by1))
    limit = PAGE if all(w <= PAGE and h <= PAGE for _, w, h in boxes) else 2 * PAGE
    place, sizes = pack(boxes, limit)
    bufs = [bytearray(pw * ph * 4) for pw, ph in sizes]
    new_rects = {}
    for cid, (aid, box, (ox, oy, w, h)) in cut.items():
        pi, px, py = place[cid]
        region = images.region(atlases[aid][6], *box)
        rw, pw = (box[2] - box[0]) * 4, sizes[pi][0]
        for row in range(box[3] - box[1]):
            d = ((py + row) * pw + px) * 4
            bufs[pi][d:d + rw] = region[row * rw:(row + 1) * rw]
        new_rects[cid] = (pi, px + ox, py + oy, px + ox + w, py + oy + h)
    pages = [(f"{name}_A{k}", pw, ph, bytes(buf)) for k, ((pw, ph), buf) in enumerate(zip(sizes, bufs))]
    stats["sub-images"] = len(subs)
    stats["pages"] = [f"{n} {w}x{h}" for n, w, h, _ in pages]

    # fonts
    classes = sorted({edit_text_class(p) for c, p in tags if c == 37} - {None})
    wanted = classes + [f for f in extra_fonts if f in FONTS and f not in classes]
    font_ids = {}
    for cls in wanted:
        if cls not in FONTS:
            raise ValueError(f"no BL2 font for {cls}")
        font_ids[cls] = next_id
        next_id += 1
    embedded, imports_wanted = [], []
    for cls in wanted:
        if bl3_fonts and cls in bl3_fonts:
            embedded += embed_font(bl3_fonts[cls], font_ids[cls], FACES[cls], THIN.get(cls, 0))
        else:
            imports_wanted.append((font_ids[cls], FONTS[cls]))
    for font in extra_fonts:
        if font not in FONTS and font not in {f for _, f in imports_wanted}:
            imports_wanted.append((next_id, font))
            next_id += 1
    stats["fonts"] = {cls: (FACES[cls] + " (BL3's, embedded)") if bl3_fonts and cls in bl3_fonts else FONTS[cls]
                      for cls in wanted}
    stats["faces"] = sorted({FACES[cls] for cls in wanted if bl3_fonts and cls in bl3_fonts}
                            | {font for _, font in imports_wanted})     # for the stamp: what face= can name
    if extra_fonts:
        stats["extra fonts"] = list(extra_fonts)

    # rebuild the top level
    exports = []
    out = []
    pages_done = False
    for c, p in tags:
        if c == 1000:
            ver, flags, fmt = struct.unpack_from("<HIH", p, 0)
            q = 8
            q += 1 + p[q]
            q += 1 + p[q]
            out.append((c, struct.pack("<HIH", BL2_EXPORTER_VERSION, flags, fmt) + p[8:q]))
        elif c == 69:
            out.append((c, b"\x00\x00\x00\x00"))
            out.extend(embedded)               # BL3's fonts, before any text field uses them
            for fid, font in imports_wanted:   # one tag per font, as BL2's own movies import them: a second font in
                imp = FONTLIB.encode() + b"\0" + b"\x01\x00" + pairs_payload([(fid, font)])
                out.append((71, imp))          # the same tag never resolved (the card's fields drew glyph boxes)
        elif c in (57, 71):
            url, q = cstr(p, 0)
            n = struct.unpack_from("<H", p, q + (2 if c == 71 else 0))[0]
            if n:
                raise ValueError(f"import of {n} symbol(s) from {url}: not handled yet")
            stats.setdefault("dropped empty imports", []).append(url)
        elif c == 76:
            items = [(cid, cls.rsplit(".", 1)[-1]) for cid, cls in pairs(p) if cid != 0]
            exports = items
            out.append((56, pairs_payload(items)))
        elif c in AS3_ONLY:
            continue
        elif c == 1009:
            if not pages_done:
                for k, (n, w, h, _) in enumerate(pages):
                    out.append((1009, image_def_payload(k, w, h, n + ".tga")))
                pages_done = True
            cid, flag = struct.unpack_from("<HH", p, 0)
            if flag == 0:
                out.append((1008, struct.pack("<6H", cid, *new_rects[cid])))
        elif c == 1008:
            cid = struct.unpack_from("<H", p, 0)[0]
            out.append((1008, struct.pack("<6H", cid, *new_rects[cid])))
        elif c == 37:
            out.append((c, fix_edit_text(p, font_ids)))
        elif c in (32, 83):
            out.append((c, linear_alpha_shape(c, p, stats)))
        elif c == 39:
            sid, frames = struct.unpack_from("<HH", p, 0)
            inner = timeline(read_tags(p, 4), scripts.get(str(sid), {}), stats)
            out.append((c, struct.pack("<HH", sid, frames) + b"".join(tag(ic, ip) for ic, ip in inner)))
        else:
            out.append((c, p))
    out = timeline(out, scripts.get("0", {}), stats, library=library)
    movie = join(BL2_SWF_VERSION, head, out)
    check(movie, len(pages))
    return movie, pages, exports, stats


def check(movie, n_pages):
    """What BL2's GFx must not see, or must be able to resolve."""
    version, _, tags = split(movie)
    assert version == BL2_SWF_VERSION
    fonts = set()
    for c, p in tags:
        assert c not in AS3_ONLY, f"AS3 tag {c} left"
        if c == 69:
            assert p[0] & 0x08 == 0
        if c == 71:
            fonts |= {cid for cid, _ in pairs(p[p.index(b"\0") + 3:])}
        if c == 75:
            fonts.add(struct.unpack_from("<H", p, 0)[0])
        if c == 1008:
            assert struct.unpack_from("<H", p, 2)[0] < n_pages
        if c == 37:
            q = rect_end(p, 2)
            assert not p[q + 1] & 0x80, "font class left"
            if p[q] & 0x01:
                assert struct.unpack_from("<H", p, q + 2)[0] in fonts, "font id not imported or embedded"

    def walk(ts):
        for c, p in ts:
            if c == 70:
                assert p[1] & 0x78 == 0, "SWF 11 / AS3 PlaceObject3 field left"
            if c == 39:
                walk(read_tags(p, 4))
    walk(tags)


# --- a subset ----------------------------------------------------------------------------------------------
DEF_CODES = {2, 22, 32, 83, 37, 39, 46, 84, 10, 48, 75, 11, 33, 34, 7, 1008, 1009, 1001, 1010, 1005, 6, 20, 21, 35, 36}


def matrix_read(b, pos):
    """((sx, sy, r0, r1, tx, ty), end) of a MATRIX: scales and rotations raw 16.16, translation in twips."""
    r = Bits(b, pos)

    def s(n):
        v = r.u(n)
        return v - (1 << n) if n and v >> (n - 1) else v
    sx = sy = 1 << 16
    r0 = r1 = 0
    if r.u(1):
        n = r.u(5)
        sx, sy = s(n), s(n)
    if r.u(1):
        n = r.u(5)
        r0, r1 = s(n), s(n)
    n = r.u(5)
    tx, ty = s(n), s(n)
    return (sx, sy, r0, r1, tx, ty), r.end()


def shape_bitmaps(code, p, matrices=False):
    """Bitmap character ids a DefineShape's fills use (initial style arrays and the records' new-style arrays);
    matrices: (id, fill matrix) pairs instead (matrix_read's tuple)."""
    out = []
    q = rect_end(p, 2)
    if code == 83:
        q = rect_end(p, q) + 1

    def fills(q):
        n = p[q]
        q += 1
        if n == 0xFF:
            n = struct.unpack_from("<H", p, q)[0]
            q += 2
        for _ in range(n):
            t = p[q]
            q += 1
            if t == 0x00:
                q += 4 if code >= 32 else 3
            elif t in (0x10, 0x12, 0x13):
                q = matrix_end(p, q)
                k = p[q] & 0x0F
                q += 1 + k * (5 if code >= 32 else 4) + (2 if t == 0x13 else 0)
            elif 0x40 <= t <= 0x43:
                bid = struct.unpack_from("<H", p, q)[0]
                out.append((bid, matrix_read(p, q + 2)[0]) if matrices else bid)
                q = matrix_end(p, q + 2)
            else:
                raise ValueError(f"fill style {t:#x}")
        return q

    def lines(q):
        n = p[q]
        q += 1
        if n == 0xFF:
            n = struct.unpack_from("<H", p, q)[0]
            q += 2
        for _ in range(n):
            q += 2
            if code == 83:
                f1 = p[q]
                q += 2
                if (f1 >> 4) & 3 == 2:
                    q += 2
                if f1 & 0x08:
                    t = p[q]
                    q += 1
                    if 0x40 <= t <= 0x43:
                        out.append(struct.unpack_from("<H", p, q)[0])
                        q = matrix_end(p, q + 2)
                    elif t in (0x10, 0x12, 0x13):
                        q = matrix_end(p, q)
                        k = p[q] & 0x0F
                        q += 1 + k * 5 + (2 if t == 0x13 else 0)
                    else:
                        q += 4
                    continue
            q += 4 if code >= 32 else 3
        return q

    q = lines(fills(q))
    r = Bits(p, q)
    nfill, nline = r.u(4), r.u(4)
    while True:
        if r.u(1) == 0:
            flags = r.u(5)
            if flags == 0:
                break
            if flags & 0x01:
                n = r.u(5)
                r.u(2 * n)
            if flags & 0x02:
                r.u(nfill)
            if flags & 0x04:
                r.u(nfill)
            if flags & 0x08:
                r.u(nline)
            if flags & 0x10:
                q = lines(fills(r.end()))
                r = Bits(p, q)
                nfill, nline = r.u(4), r.u(4)
        else:
            straight = r.u(1)
            n = r.u(4) + 2
            if straight:
                if r.u(1):
                    r.u(2 * n)
                else:
                    r.u(1)
                    r.u(n)
            else:
                r.u(4 * n)
    return out


def refs_of(code, p):
    """Character ids a definition depends on."""
    if code == 39:
        out = set()
        for c, q in read_tags(p, 4):
            if c in (26, 70) and q[0] & 0x02:
                k = (2 if c == 70 else 1) + 2
                if c == 70 and q[1] & 0x08:
                    k = cstr(q, k)[1]
                out.add(struct.unpack_from("<H", q, k)[0])
        return out
    if code in (2, 22, 32, 83):
        return set(shape_bitmaps(code, p))
    if code == 1008:
        return {struct.unpack_from("<H", p, 2)[0]}
    if code == 37:
        q = rect_end(p, 2)
        return {struct.unpack_from("<H", p, q + 2)[0]} if p[q] & 0x01 else set()
    return set()


def subset(data, roots):
    """A movie holding only the given sprites (ids) and what they draw, each exported under its name in `roots`
    ({id: name}), so convert() can make a small library out of a big screen movie. The definitions keep their
    order (and ids); the root timeline is one empty frame."""
    version, head, tags = split(data)
    defs, order = {}, []
    for c, p in tags:
        if c in DEF_CODES:
            cid = struct.unpack_from("<H", p, 0)[0]
            defs[cid] = (c, p)
            order.append(cid)
    need, todo = set(), list(roots)
    while todo:
        cid = todo.pop()
        if cid in need or cid not in defs:
            continue
        need.add(cid)
        todo.extend(refs_of(*defs[cid]))
    out = []
    for c, p in tags:
        if c in (1000, 69, 9):
            out.append((c, p))
        elif c in DEF_CODES and struct.unpack_from("<H", p, 0)[0] in need:
            out.append((c, p))
    out.append((76, pairs_payload([(cid, name) for cid, name in roots.items()])))
    out.append((1, b""))
    out.append((0, b""))
    return join(version, head, out, compress=False)


# --- inspection ---------------------------------------------------------------------------------------------
def describe(data):
    """Each sprite's export name, frame labels and named children (first placement of each name)."""
    _, _, tags = split(data)
    names = {}
    for c, p in tags:
        if c in (56, 76):
            names.update(dict(pairs(p)))
    lines = []
    for c, p in tags:
        if c != 39:
            continue
        sid, frames = struct.unpack_from("<HH", p, 0)
        labels, children, frame = [], [], 0
        for ic, ip in read_tags(p, 4):
            if ic == 1:
                frame += 1
            elif ic == 43:
                labels.append(f"{cstr(ip, 0)[0]}@{frame}")
            elif ic in (26, 70):
                depth, move, name, _ = place_info(ic, ip)
                char = None
                if ip[0] & 0x02:
                    q = (2 if ic == 70 else 1) + 2
                    if ic == 70 and ip[1] & 0x08:
                        q = cstr(ip, q)[1]
                    char = struct.unpack_from("<H", ip, q)[0]
                if name and name not in [n for n, _ in children]:
                    children.append((name, char))
        label = names.get(sid, "")
        lines.append(f"sprite {sid} {label} ({frames} frames)" + (f" labels {labels}" if labels else ""))
        for n, ch in children:
            lines.append(f"    {n} = {ch} {names.get(ch, '')}")
    return lines


def preview(movie, pages):
    """A plain SWF of a converted movie, the pages' sub-images embedded (DefineBitsLossless2), for FFDec."""
    from PIL import Image
    version, head, tags = split(movie)
    ims = [Image.frombytes("RGBA", (w, h), px) for _, w, h, px in pages]
    out = []

    for c, p in tags:
        if c == 1008:
            cid, pi, x1, y1, x2, y2 = struct.unpack_from("<6H", p, 0)
            im = ims[pi].crop((x1, y1, x2, y2))
            argb = bytearray()
            for r, g, b, a in im.getdata():
                argb += bytes((a, r * a // 255, g * a // 255, b * a // 255))
            out.append((36, struct.pack("<HBHH", cid, 5, im.width, im.height) + zlib.compress(bytes(argb), 6)))
        elif c >= 1000 or c == 71:
            continue
        else:
            out.append((c, p))
    body = head + b"".join(tag(c, p) for c, p in out)
    return b"FWS" + bytes([version]) + struct.pack("<I", 8 + len(body)) + body


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "describe":           # a movie file (.gfx / .swf) on disk
        with open(sys.argv[2], "rb") as _fh:
            print(chr(10).join(describe(_fh.read())))
    else:
        print(__doc__)
