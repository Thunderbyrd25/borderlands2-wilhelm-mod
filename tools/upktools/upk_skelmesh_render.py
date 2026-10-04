"""
Software render of a head package's SkeletalMesh on Jack's body, from several angles, to a PNG: a
small numpy z-buffer rasteriser (orthographic, flat shaded), so a neck / rim change can be checked
without launching the game. Triangles from vertex index --split on are drawn in a second colour
(the merged neck of upk_skelmesh_merge_neck.py).

    python upk_skelmesh_render.py <head.upk> <mesh path> <out.png> [--split=2877]

Written 2026-09-21 while fitting Head Case's neck: the game camera showed the neck through the open
mouth, the front / from-below views here reproduced it, and the cap / drop options were tuned on them.
"""
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upkinflate  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402
from upk_skelmesh_add_neck import parse_mesh, decode  # noqa: E402


def load(path, mesh):
    e, pos, t, hdr, bones, lods, after = parse_mesh(Package(path), mesh)
    L = lods[0]
    V = np.array([decode(b)[2] for b in L["verts"]], dtype=np.float64)
    T = np.array(L["indices"], dtype=np.int64).reshape(-1, 3)
    return V, T


def render(meshes, yaw, pitch, size=700, scale=14.0, centre=(4.0, 0.0, 146.0), zlim=(128, 175)):
    """meshes: list of (V, T, rgb). yaw: degrees around z (0 = looking from +x, the front);
    pitch: degrees, positive = camera below looking up."""
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    Ry = np.array([[cp, 0, -sp], [0, 1, 0], [sp, 0, cp]])
    R = Ry @ Rz
    img = np.zeros((size, size, 3), dtype=np.float64) + 0.15
    zbuf = np.full((size, size), -1e9)
    light = np.array([0.5, 0.3, 0.8]); light /= np.linalg.norm(light)
    for V, T, rgb in meshes:
        P = (V - np.array(centre)) @ R.T          # camera: x = depth toward viewer, y = right, z = up
        sx = size / 2 + P[:, 1] * scale
        sy_ = size / 2 - P[:, 2] * scale
        depth = P[:, 0]
        n = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        nl = np.linalg.norm(n, axis=1)
        nl[nl == 0] = 1
        n = n / nl[:, None]
        shade = 0.45 + 0.55 * np.abs(n @ light)
        for k, (a, b, c) in enumerate(T):
            xs = np.array([sx[a], sx[b], sx[c]]); ys = np.array([sy_[a], sy_[b], sy_[c]]); ds = np.array([depth[a], depth[b], depth[c]])
            x0, x1 = int(max(0, xs.min())), int(min(size - 1, xs.max()) + 1)
            y0, y1 = int(max(0, ys.min())), int(min(size - 1, ys.max()) + 1)
            if x1 <= x0 or y1 <= y0:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
            det = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(det) < 1e-9:
                continue
            l1 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / det
            l2 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / det
            l3 = 1 - l1 - l2
            inside = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
            if not inside.any():
                continue
            d = l1 * ds[0] + l2 * ds[1] + l3 * ds[2]
            sub = zbuf[y0:y1, x0:x1]
            upd = inside & (d > sub)
            sub[upd] = d[upd]
            img[y0:y1, x0:x1][upd] = np.array(rgb) * shade[k]
    return Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))


BODY = r"D:\Steam\steamapps\common\Borderlands 2\DLC\Tulip\Compat\Content\GD_Doppelganger_Streaming_SF.upk"
VIEWS = ((0, -8), (0, 8), (0, 22), (0, 35), (30, 12), (25, 35), (60, 25), (110, 15))     # (yaw, pitch; pitch > 0 = from below)


def body():
    data = upkinflate.inflate_package(open(BODY, "rb").read())
    tmp = os.path.join(os.environ.get("TEMP", "."), "streaming_render.dec")
    open(tmp, "wb").write(data)
    try:
        return load(tmp, "Quince_Char_Doppelganger.Mesh.Skel_Doppelganger_Body")
    finally:
        os.remove(tmp)


def sheet(pkg, mesh, out, split=None, size=400, scale=22, centre=(8, 0, 148)):
    BV, BT = body()
    V, T = load(pkg, mesh)
    meshes = [(BV, BT, (0.45, 0.30, 0.18))]
    if split:
        meshes += [(V, T[(T < split).all(axis=1)], (0.75, 0.75, 0.72)), (V, T[(T >= split).any(axis=1)], (0.95, 0.45, 0.25))]
    else:
        meshes += [(V, T, (0.75, 0.75, 0.72))]
    tiles = [render(meshes, yaw, pitch, size=size, scale=scale, centre=centre) for yaw, pitch in VIEWS]
    s = Image.new("RGB", (size * len(tiles), size))
    for i, t in enumerate(tiles):
        s.paste(t, (size * i, 0))
    s.save(out)
    print("wrote", out)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    split = next((int(a[8:]) for a in sys.argv[1:] if a.startswith("--split=")), None)
    sheet(args[0], args[1], args[2], split)
