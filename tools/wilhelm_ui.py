"""
Wilhelm's roster art and skill-tree icons: GD_Wilhelm_UI.upk (package UI_Wilhelm) with his character-screen icon, co-op icon and
status-menu portrait for his PlayerNameIdentifierDefinition (CharacterIconSwfMovie, CoopCharacterIconSwfMovie,
StatusMenuGFxPortrait; Gaige's stood in until 2026-10-03, user: "his icon is gaige's").

    python tools/wilhelm_ui.py [--install]

The Zane mod's route (borderlands2-zane-mod tools/zane_ui.py): BL2's icons are tiny movies with one external image
(tag 1009, "<texture>.tga" beside the movie), one shape filling a rectangle with it, one placement. His are Gaige's
movies (Tulip_Startup_SF) with only the image's file name changed and his image made at exactly her image's size, so
shape and placement stay valid. The images are TPS's own (TPS Startup: UI_CharacterIcons.WilhelmIcon_I1,
UI_HUD_CharacterIcons.Coop-wilhelm-icon, UI_CharacterPortraits.Wilhelm_I1), decoded and fitted; TPS's GFx textures
are authored for the same GFx pipeline as BL2's (SRGB off), so no alpha correction (the Zane mod's was for BL3 art).
The package is written by the Extra Skill Trees mod's writer (bl3build.package_bytes) under our names.
"""
import argparse
import os
import shutil
import struct
import sys

import texture2ddecoder
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "upktools"))
SKILL_TREES = os.path.join(os.path.dirname(REPO), "borderlands2-extra-skill-trees", "Mods", "ExtraSkillTrees")
sys.path.insert(0, SKILL_TREES)
import bl3build  # noqa: E402
import gfx_bl2 as g  # noqa: E402
import upk_reinline_from_tps as rt  # noqa: E402
import wilhelm_customs as wc  # noqa: E402
import wilhelm_inventory as wi  # noqa: E402
import wilhelm_skills as ws  # noqa: E402
from upk_dump_props import Pkg  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402

WORK = os.path.join(REPO, "work", "ui")
FILE, PACKAGE = "GD_Wilhelm_UI", "UI_Wilhelm"
# our movie <- Gaige's movie (Tulip_Startup_SF), our texture name, TPS's image (TPS Startup)
ICONS = {
    "WilhelmIcon": ("UI_Tulip_CharacterIcons.MechromancerIcon", "WilhelmIcon_I1", "UI_CharacterIcons.WilhelmIcon_I1"),
    "WilhelmCoopIcon": ("UI_Tulip_HUD_AAIcon.Coop-mechromancer-icon", "WilhelmCoopIcon_I1",
                        "UI_HUD_CharacterIcons.Coop-wilhelm-icon"),
    "WilhelmPortrait": ("UI_Tulip_CharacterPortraits.Mechromancer", "WilhelmPortrait_I1",
                        "UI_CharacterPortraits.Wilhelm_I1"),
}
DECODE = {"PF_DXT1": texture2ddecoder.decode_bc1, "PF_DXT5": texture2ddecoder.decode_bc3}
# BL2's co-op HUD icons are green (Gaige's included), TPS's teal: his is turned to her hue
RECOLOUR = {"WilhelmCoopIcon"}


def gaige_movie(path: str, package: str = wc.TULIP_STARTUP) -> bytes:
    p = Package(wc.decompressed(wc.BL2_TULIP, package))
    for i, e in enumerate(p.exports):
        if p.obj_path(i + 1) == path and (p.obj_path(e["class"]) or "").endswith("SwfMovie"):
            data = bytes(p.buf[e["off"]:e["off"] + e["size"]])
            k = min(x for x in (data.find(b"GFX"), data.find(b"CFX")) if x >= 0)
            return data[k:k + struct.unpack_from("<I", data, k + 4)[0]]
    raise SystemExit(f"{path} not in {package}")


def tps_image(path: str, package: str = "Startup") -> Image.Image:
    """TPS's texture, top mip, as RGBA."""
    src = wc.decompressed(wc.TPS_SOURCES["main"], package)
    pkg = Pkg(src)
    i = pkg.find(path, "Texture2D")
    fmt = wi.export_props(pkg, i).get("Format")
    data, w, h = rt.tps_mips(pkg, i, wc.TPS_TFC_DIRS, {})[0]
    if fmt == "PF_A8R8G8B8":
        return Image.frombytes("RGBA", (w, h), bytes(data), "raw", "BGRA")
    if fmt not in DECODE:
        raise SystemExit(f"{path}: format {fmt} not handled")
    return Image.frombytes("RGBA", (w, h), DECODE[fmt](bytes(data), w, h), "raw", "BGRA")


def gaige_image(movie: str) -> Image.Image:
    """Gaige's image for one of her movies (the texture its 1009 tag names, beside it), as RGBA."""
    for code, p in g.split(gaige_movie(movie))[2]:
        if code == 1009:
            file = g.image_def(p)[6]
    pkg = Pkg(wc.decompressed(wc.BL2_TULIP, wc.TULIP_STARTUP))
    i = pkg.find(movie.rsplit(".", 1)[0] + "." + file[:-4], "Texture2D")
    fmt = wi.export_props(pkg, i).get("Format")
    data, w, h = rt.tps_mips(pkg, i, [], {})[0]
    return Image.frombytes("RGBA", (w, h), bytes(data) if fmt == "PF_A8R8G8B8" else DECODE[fmt](bytes(data), w, h),
                           "raw", "BGRA")


def _mean_hue(img: Image.Image) -> float:
    """Mean hue (0..1, circular) of the image's opaque, saturated pixels."""
    import colorsys
    import math
    sx = sy = 0.0
    for r, gg, b, a in img.getdata():
        if a < 128:
            continue
        h, s, v = colorsys.rgb_to_hsv(r / 255, gg / 255, b / 255)
        if s > 0.25 and v > 0.2:
            sx += math.cos(2 * math.pi * h)
            sy += math.sin(2 * math.pi * h)
    return (math.atan2(sy, sx) / (2 * math.pi)) % 1.0


def rehue(img: Image.Image, like: Image.Image) -> Image.Image:
    """img's hues rotated so its mean hue is like's (TPS's teal co-op icon -> BL2's green ones)."""
    import colorsys
    shift = _mean_hue(like) - _mean_hue(img)
    out = []
    for r, gg, b, a in img.getdata():
        h, s, v = colorsys.rgb_to_hsv(r / 255, gg / 255, b / 255)
        r2, g2, b2 = colorsys.hsv_to_rgb((h + shift) % 1.0, s, v)
        out.append((round(r2 * 255), round(g2 * 255), round(b2 * 255), a))
    res = Image.new("RGBA", img.size)
    res.putdata(out)
    return res


def fit(src: Image.Image, size) -> Image.Image:
    """src cropped to its opaque part (Gaige's fill their frames; TPS's sit in larger textures) and fitted."""
    w, h = size
    bbox = src.getchannel("A").getbbox()
    if bbox and bbox != (0, 0, src.width, src.height):
        src = src.crop(bbox)
    if src.size == (w, h):
        return src
    scale = min(w / src.width, h / src.height)
    img = src.resize((max(1, round(src.width * scale)), max(1, round(src.height * scale))), Image.LANCZOS)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(img, ((w - img.width) // 2, (h - img.height) // 2))
    return out


def retarget(swf: bytes, texture: str) -> tuple:
    """Gaige's movie with its one external image renamed to our texture: (movie bytes, (w, h))."""
    ver, head, tags = g.split(swf)
    out, size = [], None
    for code, p in tags:
        if code == 1009:
            _cid, _flag, _fmt, w, h, _export, file = g.image_def(p)
            size = (w, h)
            q = 10 + 1 + p[10]
            assert p[q + 1:q + 1 + p[q]].decode("latin-1") == file
            name = (texture + ".tga").encode("latin-1")
            p = p[:q] + bytes([len(name)]) + name + p[q + 1 + p[q]:]
        out.append((code, p))
    if size is None:
        raise SystemExit("no external image in the movie")
    return g.join(ver, head, out, compress=swf[:3] == b"CFX"), size


def skill_icons() -> list:
    """(our movie, Gaige's template movie, her package, our texture, TPS image, TPS package) for every icon of his
    skill tree (tools/wilhelm_skills.py): 64x64 skill icons and the action skill's."""
    tps = Pkg(wc.decompressed(wc.TPS_SOURCES["main"], ws.TPS_STREAMING))
    out = [(icon, ws.GAIGE_SKILL_MOVIE, ws.GAIGE_STREAMING, icon + "_I1", f"{ws.TPS_ICON_GROUP}.{icon}", ws.TPS_STREAMING)
           for icon in sorted(set(ws.skills(tps).values()))]
    out.append((ws.AA_MOVIE, ws.GAIGE_AA_MOVIE, ws.GAIGE_STREAMING, ws.AA_MOVIE + "_I1", ws.TPS_AA_ICON,
                ws.TPS_STREAMING))
    return out


def build() -> str:
    os.makedirs(WORK, exist_ok=True)
    movies = []
    for obj, gaige, gpkg, texture, tps, tpkg in skill_icons():
        swf, size = retarget(gaige_movie(gaige, gpkg), texture)
        src = tps_image(tps, tpkg)
        if obj == ws.AA_MOVIE:
            x0, y0, x1, y1 = ws.AA_WINDOW
            # As TPS draws it (user's side-by-side, 2026-10-04): the face panel spans the window exactly, the drones
            # overhang the frame. The whole image is scaled so TPS's panel lands on the window (the texel aspect
            # cancels the small panel / window aspect difference) and the overhang fills the texture's margin,
            # clipped at its edges.
            px0, py0, px1, py1 = ws.AA_PANEL
            sx, sy = (x1 - x0) / (px1 - px0), (y1 - y0) / (py1 - py0)
            big = src.resize((round(src.width * sx), round(src.height * sy)), Image.LANCZOS)
            img = Image.new("RGBA", size, (0, 0, 0, 0))
            ox, oy = round(x0 - px0 * sx), round(y0 - py0 * sy)
            crop = (max(0, -ox), max(0, -oy), min(big.width, size[0] - ox), min(big.height, size[1] - oy))
            img.alpha_composite(big.crop(crop), (max(0, ox), max(0, oy)))
        else:
            img = fit(src, size)
        img.save(os.path.join(WORK, f"{obj}.png"))
        movies.append((obj, swf, [(texture, size[0], size[1], img.tobytes())]))
    print(f"{len(movies)} skill-tree icons (64x64 skills + the action skill) from TPS's {ws.TPS_ICON_GROUP}")
    for obj, (gaige, texture, tps) in ICONS.items():
        swf, size = retarget(gaige_movie(gaige), texture)
        src = tps_image(tps)
        if obj in RECOLOUR:
            src = rehue(src, gaige_image(gaige))
        img = fit(src, size)
        img.save(os.path.join(WORK, f"{obj}.png"))
        movies.append((obj, swf, [(texture, size[0], size[1], img.tobytes())]))   # the writer swaps to BGRA itself
        print(f"{obj}: {gaige} retargeted to {texture} ({size[0]}x{size[1]}) from TPS {tps} ({src.width}x{src.height})")
    # his action-skill meter: TPS's bar + Wolf's health / shield clips as a DLC bar clip (tools/wilhelm_hud.py)
    import wilhelm_hud as hud
    meter, meter_tex = hud.build()
    movies.append((hud.MOVIE, meter, hud.texture_images(meter_tex)))
    print(f"{hud.MOVIE}: TPS's bar and Wolf's bars, textures {[t[0] for t in meter_tex]}")
    bl3build.PACKAGE, bl3build.FILE = PACKAGE, FILE
    data = bl3build.package_bytes(movies)
    for line in bl3build.verify(data, movies):
        print("  verify: " + line)
    out = os.path.join(WORK, FILE + ".upk")
    open(out, "wb").write(data)
    print(f"wrote {out} ({len(data):,} B)")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true")
    args = ap.parse_args()
    out = build()
    if args.install:
        import install
        if install.game_running():
            sys.exit("Borderlands 2 is running: python tools/install.py --wait installs once it exits")
        os.makedirs(install.DEST, exist_ok=True)
        shutil.copyfile(out, os.path.join(install.DEST, FILE + ".upk"))
        print(f"installed {os.path.join(install.DEST, FILE + '.upk')}")


if __name__ == "__main__":
    main()
