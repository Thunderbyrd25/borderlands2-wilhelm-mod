"""
Check, and if need be correct, where our copies of a shared texture read the .tfc.

    python upk_match_tfc_offsets.py --from <stock.upk> [--from ...] <ours.upk> [...] [--write]

A cooked seekfree package carries its own copy of every texture it touches, so ours hold copies of
Gaige's body, head and class-mod art at her own paths. The engine keeps whichever package loaded
first, and that is only harmless while the copies agree. In Doppelganger_Startup_SF they did not:
every streamed mip pointed 79 bytes past the real one, so when our copy won the game read the wrong
place in the player's CharTextures_tulip.tfc and the class mod rendered black (fixed 2026-09-23 with
upk_match_shared_exports.py).

That tool copies whole export bytes, so it only works against the one package ours was built from:
two stock packages differ in every shared export, because the bytes hold package-local name and
object indices. This one copies nothing but the four numbers per streamed mip (BulkDataFlags /
SavedElementCount / SavedSizeOnDisk / SavedOffsetInFile), which mean the same thing in every
package, so any stock package carrying the texture can serve as the reference. Inline mips live in
the package and their offsets are meant to differ, so they are left alone - a whole-export diff of
two packages reports those as differences and they are not.

Run against all 131 customization packages and both clone packages on 2026-09-24, while looking for
the black class mods a tester without the Ultra HD pack sees: not one streamed offset was wrong. The
offsets were right and the CACHE was unreachable - GD_Doppelganger_UI.upk sits in CookedPCConsole
and Doppelganger_Startup_SF.upk belongs to our DLC, so neither can route 'CharTextures_tulip' to
DLC/Tulip/Compat/Textures. The fix was upk_inline_from_tfc.py on those six textures in both
packages, not anything this tool corrects; it stays as the audit that separates the two faults.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import upkinflate  # noqa: E402
from upk_fix_packed_mesh import trailer  # noqa: E402
from upk_fix_texture_copy import BULKDATA_STORE_IN_SEPARATE_FILE  # noqa: E402
from upk_import_shadercache import Package  # noqa: E402

TEXTURE = "Texture2D"


def opened(path):
    """A Package for a file in either layout (the game's compressed one or a built one)."""
    with open(path, "rb") as fh:
        raw = fh.read()
    data = upkinflate.inflate_package(raw)
    if data == raw:
        return Package(path)
    tmp = os.path.join(os.environ.get("TEMP", "."), os.path.basename(path) + ".tfcoff.dec")
    with open(tmp, "wb") as fh:
        fh.write(data)
    return Package(tmp)


def mips(pkg, path):
    """[(position in the trailer, flags, elements, size on disk, offset)] for one texture."""
    _e, props_end, t = trailer(pkg, path)
    q, out = 16, []
    if len(t) < q + 4:
        return out                      # a stub export with no bulk data at all
    count = struct.unpack_from("<i", t, q)[0]
    q += 4
    for _ in range(count):
        if len(t) < q + 16:
            break
        flags, elems, sod, off = struct.unpack_from("<IiiI", t, q)
        out.append((props_end + q, flags, elems, sod, off))
        q += 16 if flags & BULKDATA_STORE_IN_SEPARATE_FILE else 16 + sod
        q += 8
    return out


def class_of(pkg, i):
    cls = pkg.exports[i]["class"]
    return pkg.import_name(-cls - 1) if cls < 0 else pkg.exports[cls - 1]["name"] if cls else "Class"


def textures_of(pkg):
    return [pkg.obj_path(i + 1) for i in range(len(pkg.exports)) if class_of(pkg, i) == TEXTURE]


def reference_map(paths):
    """texture path -> streamed (index, flags, elements, size on disk, offset), from stock packages."""
    ref, clash = {}, set()
    for p in paths:
        pkg = opened(p)
        for path in textures_of(pkg):
            want = [(k, f, e, s, o) for k, (_q, f, e, s, o) in enumerate(mips(pkg, path))
                    if f & BULKDATA_STORE_IN_SEPARATE_FILE]
            if not want:
                continue
            if ref.setdefault(path, want) != want:
                clash.add(path)
    for path in sorted(clash):
        print(f"  ! {path}: the reference packages disagree, left alone")
        del ref[path]
    return ref


def fix(path, ref, write):
    pkg = Package(path)
    changed = []
    for name in textures_of(pkg):
        want = ref.get(name)
        if not want:
            continue
        got = mips(pkg, name)
        theirs = {k: (f, e, s, o) for k, f, e, s, o in want}
        for k, (q, f, e, s, o) in enumerate(got):
            if k not in theirs or not f & BULKDATA_STORE_IN_SEPARATE_FILE:
                continue
            tf, te, ts, to = theirs[k]
            if (f, e, s, o) == (tf, te, ts, to):
                continue
            if (e, s) != (te, ts):
                print(f"  ! {os.path.basename(path)} {name} mip {k}: "
                      f"{e}x{s} bytes here against {te}x{ts} there, left alone")
                continue
            struct.pack_into("<I", pkg.buf, q + 12, to)
            changed.append(f"{name} mip {k} {o} -> {to}")
    if changed and write:
        with open(path, "wb") as fh:
            fh.write(bytes(pkg.buf))
    return changed


if __name__ == "__main__":
    args, refs, ours, write = sys.argv[1:], [], [], False
    while args:
        a = args.pop(0)
        if a == "--from":
            refs.append(args.pop(0))
        elif a == "--write":
            write = True
        else:
            ours.append(a)
    if not refs or not ours:
        raise SystemExit(__doc__)
    ref = reference_map(refs)
    print(f"{len(ref)} streamed texture(s) in {len(refs)} reference package(s)")
    total = 0
    for path in ours:
        changed = fix(path, ref, write)
        total += len(changed)
        if changed:
            print(f"{os.path.basename(path)}: {len(changed)} mip offset(s) corrected")
            for c in changed[:6]:
                print(f"    {c}")
            if len(changed) > 6:
                print(f"    ... and {len(changed) - 6} more")
    print(f"{total} mip offset(s) {'corrected' if write else 'to correct'} in {len(ours)} package(s)"
          + ("" if write else "; dry run, pass --write to apply"))
