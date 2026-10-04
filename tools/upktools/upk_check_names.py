"""
Find tagged-block FNames whose index is outside the package's own name table.

    python upk_check_names.py <package.upk> [<package.upk> ...]

A copied export whose tagged block was not fully remapped, or any edit that shifted export data
without moving its offset, shows up here as a name index past the end of the table. The engine's
answer to the same condition is a fatal "Bad name index <i>/<count>" before it writes a line of
log, so this is the offline form of that crash.

Run it against a package you have NOT touched as well. The walk below is not the engine's, and a
control run is the only thing that tells a real fault from a gap in this parser: a stock Borderlands
2 Startup.upk reports 0, which is what makes a non-zero count here worth acting on.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402


def bad_names(p):
    """[(export index, file offset, name index, which field)] for every export that derails."""
    out = []
    n = len(p.names)
    for j in range(len(p.exports)):
        idx = j + 1
        cls = p.class_of(idx)
        size, off = p.exports[j][4], p.exports[j][5]
        if size == 0 or cls == "Class":
            continue
        # the body opens with a NetIndex, and a second native int for component classes
        q = off + 4 + (4 if is_component_class(cls) else 0)
        end = off + size
        while q < end:
            i = struct.unpack_from("<i", p.t, q)[0]
            if not 0 <= i < n:
                out.append((idx, q, i, "property name"))
                break
            if p.names[i] == "None":
                break
            q += 8
            i = struct.unpack_from("<i", p.t, q)[0]
            if not 0 <= i < n:
                out.append((idx, q, i, "property type"))
                break
            ptype = p.names[i]
            q += 8
            psize = struct.unpack_from("<i", p.t, q)[0]
            q += 8
            if psize < 0 or q + psize > end:
                break                      # a native tail, not a tag: nothing more to read here
            if ptype in ("StructProperty", "ByteProperty"):
                i = struct.unpack_from("<i", p.t, q)[0]
                if not 0 <= i < n:
                    out.append((idx, q, i, "struct/enum name"))
                    break
                q += 8 + psize
            elif ptype == "BoolProperty":
                q += 1
            else:
                q += psize
    return out


def main(paths):
    worst = 0
    for path in paths:
        p = Pkg(path)
        bad = bad_names(p)
        worst = max(worst, len(bad))
        print(f"{os.path.basename(path)}: {len(bad)} export(s) with an out-of-range name index "
              f"(table has {len(p.names)})")
        for idx, q, i, what in bad[:20]:
            print(f"    [{p.class_of(idx).split('.')[-1]}] {p.obj_path(idx)}")
            print(f"        {what} index {i} at offset {q}, +{q - p.exports[idx - 1][5]} into the export")
        if len(bad) > 20:
            print(f"    ... and {len(bad) - 20} more")
    return 1 if worst else 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1:]))
