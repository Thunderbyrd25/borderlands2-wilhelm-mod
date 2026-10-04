"""
Re-parent imports that hang under an EXPORT package onto import packages of the same path, so renaming those export
packages afterwards moves only the file's own objects.

    python upk_detach_imports.py <in.upk> <out.upk> <top package>[,<top package>...]

A seekfree file holds forced-export package stubs (D_Attributes, GD_Balance_HealthAndDamage, ...) and lists the BL2
objects it only references as imports whose outer is that EXPORT stub (the copier does the same: "missing outers ...
reuse our exports of the same path"). Renaming the stub (tools/wilhelm_package.py: every inherited namespace under
WilhelmCopy_) then renamed the imports' paths too: 283 references in GD_Wilhelm_SF pointed at WilhelmCopy_D_Attributes.*
and the like, which nothing has, and resolved to None in game (Wolf's projectile damage formula Init_ProjectileDamage:
every hit 0.0; his health pool 0 / 0; 2026-10-04). Import table entries only change and grow; nothing else moves.
Requires the tables-at-EOF layout (upk_relayout.py).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_fix_archetypes import Table  # noqa: E402


def _exports(tab):
    """[(outer, name index, name number)] from the export table."""
    out, p = [], tab.eo
    for _ in range(tab.ec):
        _cls, _sup, outer, nm, ni, _arch, _fl, _sz, _off, _ef, nc = struct.unpack_from("<iiiiiiQiiIi", tab.t, p)
        p += 48 + 4 * nc + 20
        out.append((outer, nm, ni))
    return out


def main(src, dst, tops):
    tab = Table(open(src, "rb").read())
    exports = _exports(tab)

    def chain(e):
        """[(name, number)] from the top package down to export e (1-based)."""
        parts = []
        while e > 0:
            outer, nm, ni = exports[e - 1]
            parts.append((nm, ni))
            e = outer
        return list(reversed(parts))

    top_names = {tab.name_index[t] for t in tops if t in tab.name_index}
    pkg_idx, core_idx = tab.ensure_name("Package"), tab.ensure_name("Core")
    # existing import packages by path, so a chain is built once
    def ipath(i):
        parts = []
        while i < 0:
            e = tab.imports[-i - 1]
            parts.append((e[5], e[6]))
            i = e[4]
        return tuple(reversed(parts)), i
    have = {}
    for k, e in enumerate(tab.imports):
        if e[2] == pkg_idx:
            path, rest = ipath(-(k + 1))
            if rest == 0:
                have[path] = -(k + 1)

    def import_chain(path):
        outer = 0
        for n in range(1, len(path) + 1):
            key = tuple(path[:n])
            if key not in have:
                entry = struct.pack("<iiiiiii", core_idx, 0, pkg_idx, 0, outer, key[-1][0], key[-1][1])
                tab.t[tab.import_end:tab.import_end] = entry
                tab.imports.append(struct.unpack("<iiiiiii", entry))
                tab.ic += 1
                tab.import_end += 28
                tab.eo += 28
                have[key] = -tab.ic
            outer = have[key]
        return outer

    moved = 0
    for k in range(len(tab.imports)):
        e = tab.imports[k]
        outer = e[4]
        if outer <= 0:
            continue
        path = chain(outer)
        if not path or path[0][0] not in top_names:
            continue
        new_outer = import_chain(path)
        struct.pack_into("<i", tab.t, tab.io + 28 * k + 16, new_outer)
        tab.imports[k] = e[:4] + (new_outer,) + e[5:]
        moved += 1
    tab.write_header()
    open(dst, "wb").write(bytes(tab.t))
    print(f"{moved} import(s) re-parented onto import packages; {tab.ic} imports now")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], [t for t in sys.argv[3].split(",") if t])
