"""
Give every imported TPS skill a BL2-style single-image icon movie.

    python upk_assign_skill_icons.py <in.upk> <out.upk> <texture group> <movie path> [<movie path> ...] [--keep-refs]

--keep-refs (the mode that works): UE3's GFx loader resolves a movie's image by the
name written in the SWF, matched against the names of the movie's References, so a
retargeted reference never draws. The movies then keep their own textures and this
tool prints PAINT <texture> <- <icon name> lines for upk_inline_texture.py to write
Jack's pixels into those textures (same 64x64 DXT5 format).

BL2's SkillDefinition has no SkillIconTextureName: it simply plays the SwfMovie
in SkillIcon, and a BL2 icon movie is one image placed on stage (see
swf_dump.py). TPS's shared movie holds 38 images and places none, so every TPS
skill showed a blank icon. Each skill under the Quince_Doppel_* Skills groups
that carries a SkillIconTextureName gets one of the spare single-image movies
given on the command line (Gaige's SkillIcon-MechroNN, 64x64 like Jack's):
the movie's References[0] is re-pointed at <texture group>.<icon name>, and
the skill's SkillIcon at the movie; helper skills (_Active/_Feedback) sharing
an icon name share the movie. Same-size in-place edits only.
"""
import io
import contextlib
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402
from upk_set_array_elem import walk  # noqa: E402
from upk_set_prop import find_prop, resolve  # noqa: E402

SKILL_GROUPS = ("Quince_Doppel_Hero.Skills.", "Quince_Doppel_GreaterGood.Skills.", "Quince_Doppel_FreeEnterprise.Skills.")


def main(src, dst, tex_group, movies, keep_refs=False):
    pkg = Pkg(src)
    data = bytearray(pkg.t)
    textures = {pkg.obj_path(j + 1).split(".")[-1]: j + 1 for j in range(len(pkg.exports))
                if pkg.obj_path(j + 1).startswith(tex_group + ".") and pkg.class_of(j + 1).endswith("Texture2D")}
    skills = []          # (path, idx, icon name), pickable skills first so they get movies before helpers
    for j in range(len(pkg.exports)):
        p = pkg.obj_path(j + 1)
        if any(p.startswith(g) for g in SKILL_GROUPS) and pkg.class_of(j + 1).endswith("SkillDefinition") and p.count(".") == 2:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                pkg.dump(j + 1)
            m = re.search(r"SkillIconTextureName = '([^']*)'", buf.getvalue())
            if m and m.group(1) in textures:
                skills.append((p, j + 1, m.group(1)))
    skills.sort(key=lambda s: ("_Active" in s[0] or "_Feedback" in s[0] or "_DownState" in s[0], s[0]))
    icon_movie = {}
    spare = list(movies)
    for path, idx, icon in skills:
        if icon not in icon_movie:
            if not spare:
                raise SystemExit(f"out of spare movies at {path} ({len(icon_movie)} icons assigned)")
            mpath = spare.pop(0)
            midx = pkg.find(mpath, "SwfMovie")       # the movie shares its path with its packed texture
            cls, sup, outer, name, size, off = pkg.exports[midx - 1]
            hits = []
            walk(pkg, off + 4, off + size, "", hits)
            refs = [h for h in hits if h[0] == "References" and h[1] == "ArrayProperty"]
            if len(refs) != 1 or refs[0][3] != 4:
                raise SystemExit(f"{mpath}: expected a one-element References array, got {[(h[0], h[3]) for h in refs]}")
            if keep_refs:
                # the movie keeps its own texture (the SWF asks for it BY NAME); the caller paints the icon into it
                own = struct.unpack_from("<i", pkg.t, refs[0][2])[0]
                print(f"PAINT {pkg.obj_path(own)} <- {icon}")
            else:
                struct.pack_into("<i", data, refs[0][2], textures[icon])
            icon_movie[icon] = (mpath, midx)
            print(f"  movie {mpath.split('.')[-1]} -> texture {icon}")
        mpath, midx = icon_movie[icon]
        at = find_prop(pkg, idx, "SkillIcon")
        if at is None:
            print(f"  WARNING {path}: no SkillIcon property; skipped")
            continue
        struct.pack_into("<i", data, at, midx)
        print(f"    {path.split('.')[-1]:26s} SkillIcon -> {mpath.split('.')[-1]}")
    open(dst, "wb").write(bytes(data))
    print(f"{len(icon_movie)} icons on {len(icon_movie)} movies, {len(skills)} skills pointed; {len(spare)} spare movie(s) left; wrote {dst}")


if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if not x.startswith("--")]
    main(a[0], a[1], a[2], a[3:], keep_refs="--keep-refs" in sys.argv)
