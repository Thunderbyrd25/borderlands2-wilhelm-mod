"""
Wilhelm's action-skill meter: TPS's own HUD pieces as one movie BL2 loads as a DLC character's bar clip.

    python tools/wilhelm_hud.py            -> work/ui/WilhelmAAMeter.gfx (+ PNGs of its textures), for a look

In TPS his bar is three clips of the main HUD movie (UI_HUD.HUD in TPS Startup; research 2026-10-07):
  - activeAbility frame "wilhelm_action" places sprite 1196 as `bar`, scale 0.66 at (318, 75.9): 110 frames, the same
    layout as Jack's meter (frames 1-96 drain, 97-110 the end burst), the Wolf icon under it;
  - p1.DroneHealth = sprite 1438 at (261, 537) and p1.DroneShield = sprite 1425 at (455, 537): 101 frames, frame 1
    full, 100 empty, 101 "none". PersonalAssistActionSkill.UpdateUI computes 99 * (1 - cur / max) + 1 from Wolf's
    HealthPool / ShieldArmor (0 = hidden) and TickActionSkillHUD gotoAndStops them when the value changes.
BL2's HUD has no such frame or clips. A DLC character's bar is an external clip loaded into
p1.activeAbility.placeholderTexture (frame "dlc", placeholder at (317.45, 84.95) in activeAbility, activeAbility at
(107.45, 431.65) in p1): this movie's root holds the three sprites by those names, at TPS's positions relative to
that origin, so they land where TPS draws them. Mods/Enforcer/hud.py drives them.

Images: the sprites' external images (tag 1009, "<texture>.tga", TPS's UI_HUD textures) are renamed WilhelmHUD_<name>
(BL2's UI_HUD has textures under some of the same names) and decoded from TPS's Startup; tools/wilhelm_ui.py packs
the movie and its textures into GD_Wilhelm_UI.
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "upktools"))
import gfx_bl2 as g  # noqa: E402  vendored (tools/gfx_bl2.py)
import wilhelm_customs as wc  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402

MOVIE = "WilhelmAAMeter"
TPS_HUD = "UI_HUD.HUD"
TEXTURE_PREFIX = "WilhelmHUD_"
BAR, HEALTH, SHIELD = 1196, 1438, 1425
# placement under the clip's root (= BL2's placeholderTexture): name, sprite, scale, x, y (pixels)
PLACE = (("bar", BAR, 0.66, 318.0 - 317.45, 75.9 - 84.95),
         ("DroneHealth", HEALTH, 1.0, 261.0 - (107.45 + 317.45), 537.0 - (431.65 + 84.95)),
         ("DroneShield", SHIELD, 1.0, 455.0 - (107.45 + 317.45), 537.0 - (431.65 + 84.95)))


def tps_movie(path: str) -> bytes:
    p = Package(wc.decompressed(wc.TPS_SOURCES["main"], "Startup"))
    for i, e in enumerate(p.exports):
        if p.obj_path(i + 1) == path and (p.obj_path(e["class"]) or "").endswith("SwfMovie"):
            data = bytes(p.buf[e["off"]:e["off"] + e["size"]])
            k = min(x for x in (data.find(b"GFX"), data.find(b"CFX")) if x >= 0)
            return data[k:k + struct.unpack_from("<I", data, k + 4)[0]]
    raise SystemExit(f"{path} not in TPS's Startup")


def _matrix(scale: float, x: float, y: float) -> bytes:
    w = g.BitWriter()
    if scale != 1.0:
        sv = round(scale * 65536)
        n = g._sbits(sv)
        w.u(1, 1)
        w.u(n, 5)
        w.s(sv, n)
        w.s(sv, n)
    else:
        w.u(0, 1)
    w.u(0, 1)                                       # no rotate / skew
    tx, ty = round(x * 20), round(y * 20)           # twips
    n = g._sbits(tx, ty)
    w.u(n, 5)
    w.s(tx, n)
    w.s(ty, n)
    return w.bytes()


def _place(depth: int, char: int, name: str, scale: float, x: float, y: float) -> bytes:
    """PlaceObject2: HasName | HasMatrix | HasCharacter."""
    return bytes([0x26]) + struct.pack("<HH", depth, char) + _matrix(scale, x, y) + name.encode("latin-1") + b"\0"


def build() -> tuple:
    """(movie bytes, [TPS texture names]) of his meter."""
    sub = g.subset(tps_movie(TPS_HUD), {BAR: "WilhelmBar", HEALTH: "DroneHealth", SHIELD: "DroneShield"})
    ver, head, tags = g.split(sub)
    used = set()
    for code, p in tags:
        if code in g.DEF_CODES and code != 1009:
            used |= g.refs_of(code, p)
    out, textures, seen = [], [], set()
    for code, p in tags:
        if code == 1009:
            cid, _flag, _fmt, w, h, _export, file = g.image_def(p)
            # TPS's HUD defines ids 1-8 again later as 4x4 weapon-texture placeholders ("weaptex4 -nopack"): the
            # first definition is the one drawn (texture1, HUD_I29), the rest and the unused ones go
            if cid in seen or cid not in used:
                continue
            seen.add(cid)
            name = file[:-4] if file.lower().endswith(".tga") else file
            textures.append((name, w, h))
            q = 10 + 1 + p[10]
            new = (TEXTURE_PREFIX + name + ".tga").encode("latin-1")
            p = p[:q] + bytes([len(new)]) + new + p[q + 1 + p[q]:]
        if code in (1, 0):
            continue                                # the subset's empty frame: ours follows
        if code == 76:
            code = 56   # subset() names its exports in a SymbolClass (AS3; convert() turns it into this): ExportAssets
        out.append((code, p))
    # the header's root frame count was the whole HUD's: one frame here (with the AS3 tag, the suspects for the crash at
    # the first cast that loaded this clip, 2026-10-07)
    head = head[:-2] + struct.pack("<H", 1)
    for depth, (name, char, scale, x, y) in enumerate(PLACE, start=1):
        out.append((26, _place(depth, char, name, scale, x, y)))
    # held still until hud.py seeks them; the Wolf bars hidden until there is a Wolf
    out.append((12, g.actions([("stop",), ("_visible", "DroneHealth", False), ("_visible", "DroneShield", False)])))
    out.append((1, b""))
    out.append((0, b""))
    return g.join(ver, head, out, compress=True), textures


def texture_images(textures, ui=None) -> list:
    """[(our texture name, w, h, RGBA bytes)] from TPS's UI_HUD textures (the movie's image sizes). ui: the running
    wilhelm_ui module (run as a script it is __main__, and a fresh import would record into a second recipe)."""
    if ui is None:
        import wilhelm_ui as ui
    out = []
    del RECIPES[:]
    for name, w, h in textures:
        img = ui.tps_image(f"UI_HUD.{name}")
        if img.size != (w, h):
            img = ui._rec(img.resize((w, h)), img, ["resize", w, h, "bicubic"])     # PIL's default filter
        out.append((TEXTURE_PREFIX + name, w, h, img.tobytes()))
        RECIPES.append(img.info["recipe"])
    return out


RECIPES = []          # texture_images' recipe per texture (tools/wilhelm_ui.py's ui_recipe.json)


if __name__ == "__main__":
    data, tex = build()
    os.makedirs(os.path.join(REPO, "work", "ui"), exist_ok=True)
    with open(os.path.join(REPO, "work", "ui", MOVIE + ".gfx"), "wb") as fh:
        fh.write(data)
    print(f"{MOVIE}: {len(data):,} B, textures {[t[0] for t in tex]}")
    for line in g.describe(data):
        print("  " + line)
