"""
Wolf's and Saint's own materials' shaders: a SeekFreeShaderCache export added to GD_Wilhelm_SF with TPS's compiled
shaders for the drones' ethereal materials (Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_CombatDrone / _SupportDrone on
TPS's Common_Co_Materials...Master_CreatureEthereal, a master BL2 has no shaders for), converted to BL2's format by the
Claptastic Voyage mod's cv_shadercache (TPS shaders run in BL2 once two parameter blocks are rewritten). The route is
the Lawbringer (Nisha) mod's tools/nisha_shaders.py, limited to the drones' materials (user, 2026-10-08: "Port TPS
materials": their digistruct in/out needs their own master).

    python tools/wilhelm_shaders.py <in.upk> <out.upk> [<tps source.upk> ...]   (tools/wilhelm_package.py runs it last)

Sources (2026-10-10): GD_Enforcer_Streaming_SF's cache, then TPS Startup's for the Vengeance Cannon's muzzle flash
(FX_CO_Wep_Laser, a Startup package in TPS); merged into one cache by tools/wilhelm_shadercache.py (BL2 reads one).

Maps written: TPS's maps whose key is a drone Material / static-permutation MIC key BL2 lacks. Keys BL2 has stay
BL2's. The blob holds absolute file offsets, so this runs after the last step that moves export data (upk_compact).
"""
import collections
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CV_TOOLS = os.path.join(os.path.dirname(REPO), "borderlands2-claptastic-voyage-mod", "tools")
NISHA_TOOLS = os.path.join(os.path.dirname(REPO), "borderlands2-lawbringer-mod", "tools")
sys.path.insert(0, HERE)
sys.path.insert(0, CV_TOOLS)
sys.path.insert(0, NISHA_TOOLS)
import wilhelm_shadercache as wsc                    # noqa: E402

TPS_STREAMING = os.path.join(REPO, "work", "tps", "GD_Enforcer_Streaming_SF.upk")
# the drones' materials: the ethereal master's namespace (WilhelmCopy_ after the package rename) and their own
DRONE_TOPS = ("WilhelmCopy_Common_Co_Materials", "Common_Co_Materials", "Weap_Co_WilhelmDrone")


def _is_drone(pkg, i: int) -> bool:
    """The drones' materials and every effect material (Saint's tree's Energize / Overcharge / Zero Hour particles,
    2026-10-08): BL2-keyed ones stay BL2's, the rest get TPS's shaders."""
    top = pkg.path(i).split(".", 1)[0]
    return top in DRONE_TOPS or top.startswith(("FX_", "WilhelmCopy_FX_"))


def add_cache(in_path: str, out_path: str, tps_path=TPS_STREAMING, log=print) -> dict:
    """The package's one SeekFreeShaderCache: the effect / drone materials' maps (_is_drone) from one TPS source
    cache or several (a list: GD_Enforcer_Streaming_SF first, then TPS's Startup for the Vengeance Cannon's muzzle
    flash; tools/wilhelm_shadercache.py merges them, the first source holding a key wins)."""
    paths = [tps_path] if isinstance(tps_path, str) else list(tps_path)
    return wsc.add_cache(in_path, out_path, paths, _is_drone, log)


if __name__ == "__main__":
    r = add_cache(sys.argv[1], sys.argv[2], sys.argv[3:] or TPS_STREAMING)
    sys.exit(1 if r["missing"] else 0)
