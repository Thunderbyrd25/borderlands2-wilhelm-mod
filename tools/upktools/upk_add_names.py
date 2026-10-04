"""
Append names to a package whose name/import/export tables sit at the END of
the file (the layout digijack_shadercache.py writes), so no export data moves.

    python upk_add_names.py <in.upk> <out.upk> <name> [<name> ...]

Updates NameCount, the import/export table offsets, and the last generation's
name count. Refuses any other table layout.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402

NAME_FLAGS = bytes.fromhex("0000000010000700")


def main(src, dst, names):
    t = bytearray(open(src, "rb").read())
    pos = 12
    n = struct.unpack_from("<i", t, pos)[0]
    pos += 4 + (n if n >= 0 else -2 * n)          # folder FString
    flags, name_count, name_off, export_count, export_off, import_count, import_off, depends_off, guids_off, igc, egc, thumb = struct.unpack_from("<IiiiIiIIIiiI", t, pos)
    # read the existing names to skip duplicates and find the table end
    p = name_off
    existing = set()
    for _ in range(name_count):
        ln = struct.unpack_from("<i", t, p)[0]
        s = t[p + 4:p + 4 + ln - 1].decode("latin1") if ln > 0 else t[p + 4:p + 4 - 2 * ln].decode("utf-16-le")[:-1]
        existing.add(s)
        p += 4 + (ln if ln > 0 else -2 * ln) + 8
    name_end = p
    assert name_end == import_off and import_off < export_off and export_off + 68 * export_count <= len(t), "tables are not name->import->export at EOF"
    pkg = Pkg(src)                                  # export entries are variable-length (net objects)
    max_export_data_end = max(e[5] + e[4] for e in pkg.exports)
    assert max_export_data_end <= name_off, "export data after the name table"
    new = [s for s in names if s not in existing]
    blob = b"".join(struct.pack("<i", len(s) + 1) + s.encode("latin1") + b"\x00" + NAME_FLAGS for s in new)
    out = bytes(t[:name_end]) + blob + bytes(t[name_end:])
    out = bytearray(out)
    delta = len(blob)
    struct.pack_into("<IiiiIiIIIiiI", out, pos, flags, name_count + len(new), name_off, export_count, export_off + delta, import_count, import_off + delta, depends_off, guids_off, igc, egc, thumb)
    gpos = pos + 48 + 16
    gen_count = struct.unpack_from("<i", out, gpos)[0]
    last = gpos + 4 + 12 * (gen_count - 1)
    ge, gn, gnet = struct.unpack_from("<iii", out, last)
    struct.pack_into("<iii", out, last, ge, gn + len(new), gnet)
    open(dst, "wb").write(bytes(out))
    print(f"added {len(new)} name(s) {new} (skipped existing {sorted(set(names) & existing)}); tables shifted by {delta} B; wrote {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
