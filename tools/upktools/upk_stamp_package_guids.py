"""
Give every inner package of our shipped files a proper, consistent GUID (in place).

    python upk_stamp_package_guids.py [--dry] <package.upk> ...

A cooked file's top-level Package exports (the packages it was cooked from, forced exports) carry
that package's GUID in the export table; the engine puts it on the in-memory package and sends it
to a joining client, which checks it against its GuidCache (build_guidcache.py). Packages our
copier tools created have a zero GUID, a few names carry different GUIDs in different files, and
one copied GUID collides with another package's. This stamps the same GUID for a name in every
file (build_guidcache.canonical_guid: a stock file's or one of our files' own GUID when the name
is a file, else uuid5 of the name; names BL2's caches know are left alone). Only the 16-byte GUID
field of the export entry changes; nothing moves. The file's own summary GUID is left alone.
"""
import glob
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from upk_decompress import fstring_len  # noqa: E402
from upk_dump_props import Pkg  # noqa: E402
import build_guidcache  # noqa: E402

def stamp(path, rules, dry=False):
    t = bytearray(open(path, "rb").read())
    if struct.unpack_from("<I", t, 4)[0] == 0x20000:
        raise SystemExit(f"{path}: whole-file compressed; decompress first")
    k = Pkg(path)
    p0 = fstring_len(t, 12)
    cflags_pos = p0 + 64 + 4 + 12 * struct.unpack_from("<i", t, p0 + 64)[0] + 8
    if struct.unpack_from("<i", t, cflags_pos + 4)[0]:
        raise SystemExit(f"{path}: chunk-compressed; decompress first")
    ec, eo = struct.unpack_from("<2i", t, p0 + 12)
    file_name = os.path.splitext(os.path.basename(path))[0]
    p = eo
    changed = []
    for i in range(1, ec + 1):
        row = struct.unpack_from("<iiiiiiIIiiIi", t, p)
        ngen = row[-1]
        guid_pos = p + 48 + 4 * ngen
        p = guid_pos + 20
        if row[2] != 0 or not k.class_of(i).endswith("Package"):
            continue
        name = k.obj_path(i)
        want = build_guidcache.canonical_guid(name, *rules)
        if want is None or name == file_name:
            continue
        have = bytes(t[guid_pos:guid_pos + 16])
        if have != want:
            changed.append((name, have.hex()[:8], want.hex()[:8]))
            if not dry:
                t[guid_pos:guid_pos + 16] = want
    if changed and not dry:
        open(path, "wb").write(bytes(t))
    return changed


def main(argv):
    dry = "--dry" in argv
    files = [a for a in argv if a != "--dry"]
    stock_caches = {}
    for c in build_guidcache.STOCK_CACHES:
        stock_caches.update(build_guidcache.cache_entries(c))
    rules = (stock_caches, build_guidcache.stock_files(), build_guidcache.our_files())
    total = 0
    for f in files:
        changed = stamp(f, rules, dry)
        total += len(changed)
        if changed:
            print(f"{os.path.basename(f)}: {len(changed)} package GUID(s){' would be' if dry else ''} stamped: " +
                  ", ".join(f"{n} {a}->{b}" for n, a, b in changed[:6]) + (" ..." if len(changed) > 6 else ""))
    print(f"{len(files)} file(s), {total} GUID(s){' to stamp' if dry else ' stamped'}")


if __name__ == "__main__":
    main(sys.argv[1:])
