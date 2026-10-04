"""
Compare the shared exports two seek-free packages both carry, and report the ones whose bytes differ.

    python upk_diff_shared.py <ours.upk> <reference.upk> [--all]

A seek-free package carries its own copy of every shared object it touches, so ours holds copies of
GD_PlayerShared, Anim_1st_Person and the rest, and whichever package loads first is the copy the
game uses for the session. A copy of a shared object that came out of the build changed is therefore
a change to the base game for every character. Bulk-data classes (textures, meshes, sounds,
animations) differ by their stream offsets alone and are skipped unless --all is given.

Run it against Gaige's GD_Tulip_Mechro_Streaming_SF.upk after any rebuild of the streaming file.
Written 2026-09-22, when the one hit it reports was the whole of the release-day recoil bug:
GD_PlayerShared.WeaponHolds1st.WeaponHold_Player_Default had a DeathTrap flag evaluator on its
BWA_FireRecoil action where the real one has none, so no gun played a recoil animation for anyone.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upkinflate  # noqa: E402
from upk_dump_props import Pkg  # noqa: E402

BULK = {"Texture2D", "StaticMesh", "SkeletalMesh", "SoundNodeWave", "AnimSequence", "SwfMovie",
        "FaceFXAnimSet", "TerrainComponent", "ShadowMap1D", "LightMapTexture2D"}


def load(path):
    """A Pkg for a file in either layout (the game's compressed one or a built decompressed one)."""
    with open(path, "rb") as fh:
        raw = fh.read()
    data = upkinflate.inflate_package(raw)
    if data == raw:
        return Pkg(path)
    tmp = os.path.join(os.environ.get("TEMP", "."), os.path.basename(path) + ".diffshared.dec")
    with open(tmp, "wb") as fh:
        fh.write(data)
    return Pkg(tmp)


def main(ours, ref, everything=False):
    a, b = load(ours), load(ref)
    ia = {a.full_path(i): i for i in range(1, len(a.exports) + 1)}
    ib = {b.full_path(i): i for i in range(1, len(b.exports) + 1)}
    shared = sorted(set(ia) & set(ib))
    out = []
    for p in shared:
        cls = a.class_of(ia[p]).split(".")[-1]
        if cls in BULK and not everything:
            continue
        ea, eb = a.exports[ia[p] - 1], b.exports[ib[p] - 1]
        if a.t[ea[5]:ea[5] + ea[4]] != b.t[eb[5]:eb[5] + eb[4]]:
            out.append((cls, p, ea[4], eb[4]))
    print(f"{len(ia)} exports here, {len(ib)} there, {len(shared)} shared paths; {len(out)} differ"
          + ("" if everything else f" (bulk-data classes skipped: {', '.join(sorted(BULK))})"))
    for cls, p, la, lb in out:
        print(f"   {cls:26} {p}  {la} vs {lb} bytes")
    return 1 if out else 0


if __name__ == "__main__":
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    sys.exit(main(args[0], args[1], "--all" in sys.argv))
