"""
Catalogue every ArrayProperty in the game's script packages by its element type, so the export
copier knows which 4-byte-per-element arrays hold object references without a hand-kept list.

    python upk_object_arrays.py <Core.upk> <Engine.upk> <GearboxFramework.upk> <WillowGame.upk> ... > object_arrays.json

An ArrayProperty export owns one child export (same name) whose class is the element type
(PackageAssetLibrary.SublibraryLinks.SublibraryLinks [ObjectProperty]). The JSON maps the array's
name to the set of element property classes seen game-wide; a name is treated as an object array
only when every class that declares it agrees (2026-09-15: TitleList/PrefixList/CustomPresentations
of the copied class mods had kept TPS's raw indices -> pointed at random imports).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package  # noqa: E402

OBJECT_KINDS = {"ObjectProperty", "ClassProperty", "ComponentProperty", "InterfaceProperty"}


def catalogue(paths):
    kinds = {}
    for path in paths:
        p = Package(path)
        arrays = {}
        for j, e in enumerate(p.exports):
            cls = (p.obj_path(e["class"]) if e["class"] else "Class").split(".")[-1]
            if cls == "ArrayProperty":
                arrays[j + 1] = p.obj_path(j + 1).split(".")[-1]
        for j, e in enumerate(p.exports):
            if e["outer"] in arrays:
                cls = (p.obj_path(e["class"]) if e["class"] else "Class").split(".")[-1]
                kinds.setdefault(arrays[e["outer"]], set()).add(cls)
    return kinds


def load(json_path):
    """name -> True (object array everywhere) / False (never) / None (ambiguous)"""
    data = json.load(open(json_path))
    out = {}
    for name, ks in data.items():
        obj = [k in OBJECT_KINDS for k in ks]
        out[name] = True if all(obj) else False if not any(obj) else None
    return out


if __name__ == "__main__":
    kinds = catalogue(sys.argv[1:])
    print(json.dumps({k: sorted(v) for k, v in sorted(kinds.items())}, indent=0))
