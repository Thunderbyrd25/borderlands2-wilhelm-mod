"""
Add an import entry (with its package outer chain) so a BL2 object that no
export or import in our file names yet can be referenced.

    python upk_add_import.py <in.upk> <out.upk> '<full path>|<class package>|<class name>' [...]

e.g. 'FX_CHAR_Shared_Shield.Particles.Novas.Part_Shock_Nova_Shield_Explosion|Engine|ParticleSystem'
Missing outers are added as Core.Package imports (or reuse our exports of the
same path). Requires the tables-at-EOF layout (digijack_shadercache.py).
Used 2026-09-13 to give the Digi-Jacks' Potential / Optimism explosions BL2's
nova particles.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402
from upk_fix_archetypes import Table  # noqa: E402


def main(src, dst, specs):
    pkg = Pkg(src)
    tab = Table(pkg.t)
    paths = {pkg.full_path(j + 1): j + 1 for j in range(len(pkg.exports))}
    paths.update({pkg.full_path(-(i + 1)): -(i + 1) for i in range(len(pkg.imports))})

    def ensure(path, class_pkg, class_name):
        if path in paths:
            return paths[path]
        outer_path, _, leaf = path.rpartition(".")
        outer = ensure(outer_path, "Core", "Package") if outer_path else 0
        idx = tab.add_import(class_pkg, class_name, outer, leaf)
        paths[path] = idx
        print(f"  import #{idx}: {path} [{class_pkg}.{class_name}] outer {outer_path or '-'}")
        return idx

    for spec in specs:
        path, class_pkg, class_name = spec.split("|")
        ensure(path, class_pkg, class_name)
    tab.write_header()
    open(dst, "wb").write(bytes(tab.t))
    print(f"imports now {tab.ic}, names {tab.nc}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
