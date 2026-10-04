"""
Catalogue every UComponent subclass in Borderlands 2's script packages (component_classes.json).

    python upk_component_classes.py <decompressed script package> [...]

A component's export data starts with TemplateOwnerClass and then NetIndex, 8 bytes where any other
object has 4, so a tool that gets the class wrong reads every tag four bytes early and rewrites a
block it has misread. upk_dump_props.is_component_class guessed from the name ("...Component",
"Distribution..."); WillowPointLight is a PointLightComponent and fits neither, and copied point
lights came out scrambled ("Bad name index 22112/1483" on load, 2026-09-26). This walks
each class export's SuperStruct instead, across packages by class name (script class names are unique
game-wide), and keeps every class whose chain reaches Core.Component. The script packages are fully
compressed: upk_decompress_full.py them first.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "component_classes.json")


def main(paths):
    parent = {}
    for path in paths:
        pkg = Pkg(path)
        for j, e in enumerate(pkg.exports):
            if pkg.class_of(j + 1) != "Class":
                continue
            sup = e[1]
            parent[e[3]] = pkg.full_path(sup).split(".")[-1] if sup else None
    components = set()
    for cls in parent:
        seen, c = set(), cls
        while c and c not in seen:
            if c == "Component":
                components.add(cls)
                break
            seen.add(c)
            c = parent.get(c)
    components.discard("Component")
    with open(OUT, "w", newline="\n") as fh:
        json.dump(sorted(components), fh, indent=0)
    misses = sorted(c for c in components if not (c.endswith("Component") or c.startswith("Distribution")))
    print(f"{len(parent)} classes, {len(components)} components -> {OUT}")
    print(f"{len(misses)} the name test misses: {misses}")


if __name__ == "__main__":
    main(sys.argv[1:])
