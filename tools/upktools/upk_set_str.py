"""
Replace a top-level StrProperty of an export with text of any length: the
export's data is re-emitted at the end of the file with the tag resized.

    python upk_set_str.py <in.upk> <out.upk> <export path> <PropertyName> <new text>
    python upk_set_str.py <in.upk> <out.upk> <export path> <PropertyName> --sub <old> <new>   (substring edit; empty <new> deletes)
    python upk_set_str.py <in.upk> <export path> <PropertyName> --show

Latin-1 when possible, UTF-16 otherwise (TPS's curly quotes). Run digijack_shadercache.py
afterwards before any tool that needs the tables at EOF. Used 2026-09-13 to
strip TPS's orange <font> quote tags from skill descriptions: BL2's card
coloured the per-rank stat lines with them.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_rename_export import entry_positions  # noqa: E402
from upk_set_array_elem import walk  # noqa: E402


def read_str(t, at):
    n = struct.unpack_from("<i", t, at)[0]
    if n < 0:
        return t[at + 4:at + 4 - 2 * n].decode("utf-16-le")[:-1]
    return t[at + 4:at + 4 + n].decode("latin1")[:-1]


def main(argv):
    show = "--show" in argv
    args = [a for a in argv if a not in ("--show", "--sub")]
    src = args[0]
    pkg = Pkg(src)
    if show:
        path, prop = args[1], args[2]
    else:
        dst, path, prop = args[1], args[2], args[3]
    idx = pkg.find(path)
    cls, sup, outer, name, size, off = pkg.exports[idx - 1]
    hdr = 8 if is_component_class(pkg.class_of(idx)) else 4
    hits = []
    walk(pkg, off + hdr, off + size, "", hits)
    match = [h for h in hits if h[0] == prop and h[1] == "StrProperty"]
    if len(match) != 1:
        raise SystemExit(f"{prop}: {len(match)} StrProperty matches")
    _, _, at, psize = match[0]
    old = read_str(pkg.t, at)
    if show:
        print(repr(old))
        return
    if "--sub" in argv:
        sub_old, sub_new = args[4], args[5] if len(args) > 5 else ""
        if sub_old not in old:
            raise SystemExit(f"{sub_old!r} not in the current text")
        new = old.replace(sub_old, sub_new)
    else:
        new = args[4]
    try:
        body = new.encode("latin1") + b"\x00"
        new_payload = struct.pack("<i", len(body)) + body
    except UnicodeEncodeError:                       # TPS stores curly quotes as UTF-16 (negative length)
        body = (new + "\x00").encode("utf-16-le")
        new_payload = struct.pack("<i", -(len(new) + 1)) + body
    size_field = at - 8            # tag: name(8) type(8) size(4) index(4) payload
    data = bytearray(pkg.t)
    blob = bytes(data[off:size_field]) + struct.pack("<i", len(new_payload)) + bytes(data[size_field + 4:at]) + new_payload + bytes(data[at + psize:off + size])
    new_off = len(data)
    data += blob
    p = entry_positions(data)[idx - 1]
    struct.pack_into("<ii", data, p + 32, len(blob), new_off)
    open(dst, "wb").write(bytes(data))
    print(f"{path}.{prop}: {len(old)} -> {len(new)} chars; export {size} B @ {off} -> {len(blob)} B @ {new_off}; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1:])
