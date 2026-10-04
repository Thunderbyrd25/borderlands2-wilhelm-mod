"""
Rewrite a package in the stock cooked layout: summary, name / import / export / depends tables,
then every export's data after them, with TotalHeaderSize set to where the data starts.

    python upk_canonical.py <in.upk> <out.upk> [--dry] [--summary-from=<stock.upk>]

The summary is everything before the first table. Once a package has been through upk_relayout.py
its tables sit at EOF, so the first table offset no longer marks the end of the summary and the old
tables would be carried along inside the header as dead weight (4.8 MB on Startup). --summary-from
takes the length from the untouched package the build started with; the summary itself is unchanged
by the relayout, which only patches offsets in place.

The other layout tools here put the tables at the END of the file (upk_relayout.py,
digijack_shadercache.py, upk_compact.py), because the copy / add-name / add-import tools need to
append to them without moving export data. Ordinary packages load fine that way: the Doppelganger
DLC packages have shipped like that for weeks.

`Startup.upk` does not. It is listed in [Engine.StartupPackages] with bSerializeStartupPackagesFromMemory
and bFullyCompressStartupPackages, a different load path from an ordinary package, and a Startup
whose tables sit past TotalHeaderSize kills the game before the log reaches FaceFX: an access
violation under GetOutermost reading a small address, with INDEX_NONE in two registers. Proven on
2026-09-23 with a package whose 55087 exports were every one byte-identical to the stock file, the
only difference being that it had been through upk_relayout.py. So anything bound for Startup.upk
ends here, after the copies and the native-block fixes.

Verified by identity: run on a stock decompressed Startup.upk it reproduces it byte for byte.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_compact import bulk_headers  # noqa: E402
from upk_import_shadercache import Package, _generations_pos  # noqa: E402

TOTAL_HEADER_SIZE_POS = 8          # tag(4) + file/licensee version(4)


def summary_end(pkg):
    tables = [pkg.name_off, pkg.import_off, pkg.export_off]
    if pkg.summary_pos < pkg.depends_off:
        tables.append(pkg.depends_off)
    return min(t for t in tables if t > 0)


def main(src, dst, dry=False, summary_from=None):
    pkg = Package(src)
    buf = pkg.buf
    prefix_end = summary_end(Package(summary_from)) if summary_from else summary_end(pkg)
    prefix = bytearray(buf[:prefix_end])

    names = bytearray()
    for s_, fl in pkg.names:
        enc = s_.encode("latin-1") + bytes(1)
        names += struct.pack("<i", len(enc)) + enc + fl
    imports = b"".join(pkg.imports)
    # one empty array per export, which is what a cooked depends map holds
    depends = bytes(4 * len(pkg.export_raw))

    name_off = len(prefix)
    import_off = name_off + len(names)
    export_off = import_off + len(imports)
    export_len = sum(len(r) for r in pkg.export_raw)
    depends_off = export_off + export_len
    header_size = depends_off + len(depends)

    out = bytearray()
    new_raw = []
    rebased = 0
    for e, raw in zip(pkg.exports, pkg.export_raw):
        data = bytearray(buf[e["off"]:e["off"] + e["size"]])
        new_off = header_size + len(out)
        if e["size"] >= 16:
            for p, _ in bulk_headers(data, e["off"]):
                struct.pack_into("<i", data, p, new_off + p + 4)
                rebased += 1
        entry = bytearray(raw)
        struct.pack_into("<ii", entry, 32, e["size"], new_off)
        new_raw.append(bytes(entry))
        out += data

    struct.pack_into("<IiiiIiII", prefix, pkg.summary_pos, pkg.flags, len(pkg.names), name_off,
                     len(new_raw), export_off, len(pkg.imports), import_off, depends_off)
    struct.pack_into("<i", prefix, TOTAL_HEADER_SIZE_POS, header_size)
    gen_pos = _generations_pos(pkg)
    gcount, = struct.unpack_from("<i", prefix, gen_pos)
    if 0 < gcount < 64:
        struct.pack_into("<ii", prefix, gen_pos + 4 + 12 * (gcount - 1), len(new_raw), len(pkg.names))

    final = bytes(prefix) + bytes(names) + imports + b"".join(new_raw) + depends + bytes(out)
    assert len(final) == header_size + len(out), "header size does not match what was written"

    print(f"{os.path.basename(src)}: {len(buf)} -> {len(final)} B; header {header_size} "
          f"(names {name_off}, imports {import_off}, exports {export_off}, depends {depends_off}); "
          f"{rebased} bulk offset(s) rebased")
    if dry:
        return
    with open(dst, "wb") as fh:
        fh.write(final)

    # every export must come back byte for byte, bulk offsets aside: read the result off disk
    check = Package(dst)
    bad = []
    for j, e in enumerate(check.exports):
        was = bytes(buf[pkg.exports[j]["off"]:pkg.exports[j]["off"] + pkg.exports[j]["size"]])
        now = bytes(check.buf[e["off"]:e["off"] + e["size"]])
        if now != was and not bulk_headers(bytearray(was), pkg.exports[j]["off"]):
            bad.append(j)
    if bad:
        raise SystemExit(f"{len(bad)} export(s) changed with no bulk header to explain it, e.g. {bad[:5]}")
    print(f"wrote {dst}; {len(check.exports)} export(s) verified")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2], "--dry" in sys.argv,
         next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--summary-from=")), None))
