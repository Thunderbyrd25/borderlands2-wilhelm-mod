"""
Find imports whose ClassPackage disagrees with every other import of the same class.

    python upk_check_imports.py <package.upk> [<package.upk> ...]

An ImportTable entry is (ClassPackage, ClassName, Outer, ObjectName). UE3 resolves the import's
CLASS as ClassPackage.ClassName, so an entry naming the right class in the wrong package - say
WillowGame.AttributeDefinition when AttributeDefinition lives in Engine - cannot be resolved and
the reference silently becomes None. Nothing warns: the package loads, the object it points at is
resident, and upk_dump_props prints the reference exactly as if it worked, because the dumper only
shows ClassName.

That cost a long hunt on 2026-09-23. Sponsored By's element conditional has one evaluator per
element; the slag one read WeaponDamage_Is_Amp through an import whose ClassPackage said
WillowGame, so its AttributeOperand1 came back None in game, the condition could never be true, and
every slag shot fell through to the Normal branch while the other four elements worked. On disk the
evaluator was byte-identical to the working ones apart from the import index.

The check is statistical rather than a table of known classes: for each ClassName, whichever
ClassPackage the majority of imports use is taken as right, and the minority is reported. That
catches a hand-edited or tool-added import without needing to know the engine's class layout.
"""
import struct
import sys
from collections import defaultdict
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402


def suspects(path):
    pkg = Pkg(path)
    t = pkg.t
    pos = 12
    _, pos = pkg.fstring(pos)
    _f, _nc, _no, _ec, _eo, ic, io = struct.unpack_from("<IiiiIiI", t, pos)
    by_class = defaultdict(lambda: defaultdict(list))
    for i in range(ic):
        cp, _cpn, cn, _cnn, _outer, nm, _nmn = struct.unpack_from("<iiiiiii", t, io + i * 28)
        by_class[pkg.names[cn]][pkg.names[cp]].append((i, pkg.names[nm]))
    out = []
    for cls, pkgs in sorted(by_class.items()):
        if len(pkgs) < 2:
            continue
        order = sorted(pkgs.items(), key=lambda kv: -len(kv[1]))
        major, majority = order[0][0], len(order[0][1])
        for cp, entries in order[1:]:
            for i, nm in entries:
                out.append((i, cls, cp, major, majority, nm))
    return out


if __name__ == "__main__":
    total = 0
    for path in sys.argv[1:]:
        found = suspects(path)
        total += len(found)
        print(f"{os.path.basename(path)}: {len(found)} suspect import(s)")
        for i, cls, cp, major, majority, nm in found:
            print(f"    import[{i}] {nm} ({cls}): ClassPackage {cp!r}, "
                  f"but {majority} other {cls} import(s) say {major!r}")
    sys.exit(1 if total else 0)
