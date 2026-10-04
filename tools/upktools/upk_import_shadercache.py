"""
Carry a TPS package's SeekFreeShaderCache into a BL2 package.

Why: a UE3 material is a description (what UPK Explorer imports) plus a
compiled shader. TPS packages ship their materials' shaders inside the package
as a `SeekFreeShaderCache` export; BL2 keeps every shader in one global
RefShaderCache instead. So a TPS material imported with UPK Explorer has no
shader in BL2 and renders as the default material. This appends the TPS
cache to our package with its contents rewritten for our file:

  * every FName inside the blob remapped to our name table (names appended
    when missing); shader type names, vertex factory names, uniform
    expression class names, parameter names, static parameter names;
  * every absolute file offset inside the blob (the per-shader and per-
    material-map skip offsets) rebased to where the blob lands in our file.

The blob layout (verified against the TPS file, package version 832/46):
  NetIndex(int) | FName "None" (empty property list) | int | byte platform
  | N x (FName shaderType, DWORD crc)
  | int numShaders | numShaders x (FName type, GUID id, int absSkip, body)
  |   body: FShader -> contains FUniformExpressionSet entries:
  |         (FName exprClass [, FName parameterName [, ...]])
  | M x (FName vertexFactory, DWORD crc)
  | int numMaterialMaps | each: FStaticParameterSet (GUID, 4 arrays of
  |   (FName, ...)), int ver, int licVer, int, int absSkip, ... shader refs
  |   as (FName type, GUID id, FName type) ..., FString friendly name ...

Names inside shader bodies and material maps are found by scanning each
bounded region for (nameIndex, 0) pairs whose name is in the set of names the
cache is known to use (the CRC-map names, all FMaterialUniformExpression*
classes, and the parameter names that follow *Parameter expression classes),
which is unambiguous in practice: an accidental match needs a random 32-bit
word equal to one of those indices immediately followed by a zero word.

Package integration appends everything at the end of the file; the blob,
then relocated copies of the name, import, export and depends tables; and
repoints the summary. Nothing already in the file moves, so no bulk-data
offsets inside existing exports change. UPK Explorer will rewrite the file
cleanly the next time it saves; run this tool again afterwards in "refresh"
mode (it detects the existing export and rewrites its data in place with the
skip offsets rebased), because a UPK Explorer save moves the blob.

Usage:
  python upk_import_shadercache.py <tps_decompressed.upk> <bl2_target.upk> <out.upk>
"""
import struct
import sys

from upk_stale_refs import read_fstring

CACHE_EXPORT_NAME = "SeekFreeShaderCache"


# --------------------------------------------------------------------------- package I/O
class Package:
    def __init__(self, path):
        self.path = path
        self.buf = bytearray(open(path, "rb").read())
        b = self.buf
        (self.tag, self.ver, self.lic, self.header_size) = struct.unpack_from("<IhhI", b, 0)
        assert self.tag == 0x9E2A83C1, "not a UE3 package"
        pos = 12
        self.folder, pos = read_fstring(b, pos)
        self.summary_pos = pos
        (self.flags, self.name_count, self.name_off, self.export_count, self.export_off,
         self.import_count, self.import_off, self.depends_off) = struct.unpack_from("<IiiiIiII", b, pos)
        # names: (string, flags u64)
        self.names = []
        p = self.name_off
        for _ in range(self.name_count):
            s, p = read_fstring(b, p)
            fl = b[p: p + 8]
            p += 8
            self.names.append((s, bytes(fl)))
        self.name_index = {s: i for i, (s, _) in enumerate(self.names)}
        # imports: raw 28-byte entries
        self.imports = []
        p = self.import_off
        for _ in range(self.import_count):
            self.imports.append(bytes(b[p: p + 28]))
            p += 28
        # exports: raw entries (variable: 48 + 4*net + 16 + 4)
        self.exports = []
        self.export_raw = []
        p = self.export_off
        for _ in range(self.export_count):
            (cls, sup, outer) = struct.unpack_from("<iii", b, p)
            name_idx, name_num = struct.unpack_from("<ii", b, p + 12)
            (arch,) = struct.unpack_from("<i", b, p + 20)
            (serial_size, serial_off) = struct.unpack_from("<ii", b, p + 32)
            (net_count,) = struct.unpack_from("<i", b, p + 44)
            size = 48 + 4 * net_count + 16 + 4
            self.exports.append({"class": cls, "super": sup, "outer": outer, "name": self.names[name_idx][0] + (f"_{name_num - 1}" if name_num else ""),
                                 "arch": arch, "size": serial_size, "off": serial_off, "entry_pos": p, "entry_len": size})
            self.export_raw.append(bytes(b[p: p + size]))
            p += size
        self.export_table_end = p

    # ---- helpers
    def name(self, i):
        return self.names[i][0]

    def import_name(self, i):
        idx, num = struct.unpack_from("<ii", self.imports[i], 20)
        return self.name(idx) + (f"_{num - 1}" if num else "")

    def import_class(self, i):
        idx, _ = struct.unpack_from("<ii", self.imports[i], 8)
        return self.name(idx)

    def import_outer(self, i):
        (outer,) = struct.unpack_from("<i", self.imports[i], 16)
        return outer

    def obj_path(self, index):
        parts, guard = [], 0
        while index != 0 and guard < 32:
            guard += 1
            if index > 0:
                e = self.exports[index - 1]
                parts.append(e["name"])
                index = e["outer"]
            else:
                i = -index - 1
                parts.append(self.import_name(i))
                index = self.import_outer(i)
        return ".".join(reversed(parts))

    def find_export(self, path):
        for i in range(len(self.exports)):
            if self.obj_path(i + 1) == path:
                return i
        return None

    def find_import(self, path):
        for i in range(len(self.imports)):
            if self.obj_path(-(i + 1)) == path:
                return i
        return None

    def ensure_name(self, s, flags=None):
        if s in self.name_index:
            return self.name_index[s]
        # QWORD flags as every cooked BL2 name carries them: RF_TagExp | RF_LoadForClient/Server/Edit
        self.names.append((s, flags or bytes([0, 0, 0, 0, 0x10, 0, 7, 0])))
        self.name_index[s] = len(self.names) - 1
        return self.name_index[s]


# --------------------------------------------------------------------------- blob remap
class Remapper:
    def __init__(self, src: Package, dst: Package, blob: bytes, src_blob_off: int):
        self.src, self.dst, self.blob, self.src_off = src, dst, bytearray(blob), src_blob_off
        self.out = bytearray(blob)
        self.name_positions = []   # blob offsets of FName pairs
        self.offset_positions = []  # blob offsets of absolute-file-offset ints
        self.known = set()          # source name indices the cache legitimately uses

    def src_name_at(self, p):
        a, b = struct.unpack_from("<ii", self.blob, p)
        return a, b

    def take_name(self, p):
        a, b = self.src_name_at(p)
        assert 0 <= a < len(self.src.names) and b == 0, f"bad FName at blob {p}: ({a},{b})"
        self.name_positions.append(p)
        self.known.add(a)
        return p + 8

    def take_offset(self, p):
        self.offset_positions.append(p)
        (v,) = struct.unpack_from("<i", self.blob, p)
        return v - self.src_off, p + 4

    def scan_region(self, start, end, allowed):
        """Mark every (idx,0) pair in [start,end) whose name index is in `allowed`."""
        p = start
        while p + 8 <= end:
            a, b = struct.unpack_from("<ii", self.blob, p)
            if b == 0 and a in allowed:
                self.name_positions.append(p)
                p += 8
                # a *Parameter expression class is followed by the parameter's FName
                if self.src.name(a).startswith("FMaterialUniformExpression") and self.src.name(a).endswith("Parameter") and p + 8 <= end:
                    pa, pb = struct.unpack_from("<ii", self.blob, p)
                    if pb == 0 and 0 <= pa < len(self.src.names):
                        self.name_positions.append(p)
                        self.known.add(pa)
                        p += 8
                continue
            p += 1

    def walk(self):
        b = self.blob
        p = 0
        p += 4                       # NetIndex
        p = self.take_name(p)        # "None"
        p += 4                       # int (10)
        p += 1                       # platform byte
        (n,) = struct.unpack_from("<i", b, p)
        p += 4
        for _ in range(n):           # shader type CRC map
            p = self.take_name(p)
            p += 4
        (nshaders,) = struct.unpack_from("<i", b, p)
        p += 4
        expr_classes = {i for i, (s, _) in enumerate(self.src.names) if s.startswith("FMaterialUniformExpression")}
        shader_bodies = []
        for _ in range(nshaders):
            p = self.take_name(p)    # type
            p += 16                  # GUID
            end, p = self.take_offset(p)
            assert 0 < end <= len(b) and end > p, "shader skip offset out of range"
            shader_bodies.append((p, end))
            p = end
        (m,) = struct.unpack_from("<i", b, p)
        p += 4
        for _ in range(m):           # vertex factory CRC map
            p = self.take_name(p)
            p += 4
        (nmaps,) = struct.unpack_from("<i", b, p)
        p += 4
        map_regions = []
        for _ in range(nmaps):
            p += 16                  # BaseMaterialId
            for arr in ("switch", "mask", "normal", "terrain"):
                (c,) = struct.unpack_from("<i", b, p)
                p += 4
                for _k in range(c):
                    p = self.take_name(p)
                    p += {"switch": 24, "mask": 36, "normal": 21, "terrain": 24}[arr]
            p += 12                  # ver, licver, int
            end, p = self.take_offset(p)
            assert 0 < end <= len(b) and end > p, "material map skip offset out of range"
            map_regions.append((p, end))
            p = end
        self.tail_start = p
        # names inside bodies and maps
        allowed = set(self.known) | expr_classes
        for s, e in shader_bodies:
            self.scan_region(s, e, allowed)
        allowed = set(self.known) | expr_classes
        for s, e in map_regions:
            self.scan_region(s, e, allowed)
        return nshaders, nmaps, len(b) - p

    def apply(self, dst_blob_off):
        """Rewrite names -> dst indices and offsets -> dst file offsets. Returns bytes."""
        out = bytearray(self.blob)
        seen = set()
        added = []
        for p in sorted(set(self.name_positions)):
            if p in seen:
                continue
            seen.add(p)
            a, b = struct.unpack_from("<ii", self.blob, p)
            s, fl = self.src.names[a]
            before = len(self.dst.names)
            di = self.dst.ensure_name(s, fl)
            if len(self.dst.names) > before:
                added.append(s)
            struct.pack_into("<ii", out, p, di, b)
        for p in self.offset_positions:
            (v,) = struct.unpack_from("<i", self.blob, p)
            struct.pack_into("<i", out, p, v - self.src_off + dst_blob_off)
        return bytes(out), len(seen), added


# --------------------------------------------------------------------------- integration
def build(src_path, dst_path, out_path):
    src = Package(src_path)
    dst = Package(dst_path)
    si = src.find_export(CACHE_EXPORT_NAME)
    assert si is not None, "source has no SeekFreeShaderCache export"
    se = src.exports[si]
    blob = bytes(src.buf[se["off"]: se["off"] + se["size"]])
    rm = Remapper(src, dst, blob, se["off"])
    nshaders, nmaps, tail = rm.walk()
    print(f"source cache: {len(blob)} bytes, {nshaders} shaders, {nmaps} material maps, {len(set(rm.name_positions))} name refs, {len(rm.offset_positions)} offsets, {tail} tail bytes")

    existing = dst.find_export(CACHE_EXPORT_NAME)
    if existing is not None:
        de = dst.exports[existing]
        assert de["size"] == len(blob), f"existing export size {de['size']} != source {len(blob)}"
        data, nnames, added = rm.apply(de["off"])
        assert not added, f"refresh mode needs no new names, but would add {added[:5]}"
        dst.buf[de["off"]: de["off"] + len(data)] = data
        open(out_path, "wb").write(bytes(dst.buf))
        print(f"REFRESHED existing export in place at {de['off']} ({nnames} names) -> {out_path}")
        return

    # new blob goes at EOF
    blob_off = len(dst.buf)
    data, nnames, added = rm.apply(blob_off)
    print(f"remapped {nnames} name refs; {len(added)} names added to the table (e.g. {added[:4]})")

    # import: Engine.ShaderCache (class)
    cls_import = dst.find_import("Engine.ShaderCache")
    if cls_import is None:
        engine_pkg = dst.find_import("Engine")
        assert engine_pkg is not None, "no 'Engine' package import in target"
        core, klass = dst.ensure_name("Core"), dst.ensure_name("Class")
        shader_cache = dst.ensure_name("ShaderCache")
        entry = struct.pack("<iiiiiii", core, 0, klass, 0, -(engine_pkg + 1), shader_cache, 0)
        dst.imports.append(entry)
        cls_import = len(dst.imports) - 1
        print("added import Engine.ShaderCache")

    # export entry: mirror the source entry, with our indices
    sraw = src.export_raw[si]
    (s_flags_lo, s_flags_hi) = struct.unpack_from("<II", sraw, 24)
    (s_export_flags,) = struct.unpack_from("<I", sraw, 40)
    name_idx = dst.ensure_name(CACHE_EXPORT_NAME)
    entry = struct.pack("<iiiiiiIIiiIi", -(cls_import + 1), 0, 0, name_idx, 0, 0, s_flags_lo, s_flags_hi,
                        len(data), blob_off, s_export_flags, 0) + b"\0" * 16 + struct.pack("<I", 0)
    # (NetObjectCount 0 -> no net objects; GUID zero; PackageFlags 0)

    # depends map: existing entries + one empty
    depends = []
    p = dst.depends_off
    ok = True
    for _ in range(dst.export_count):
        if p + 4 > len(dst.buf):
            ok = False
            break
        (c,) = struct.unpack_from("<i", dst.buf, p)
        if c < 0 or c > 4096:
            ok = False
            break
        depends.append(bytes(dst.buf[p: p + 4 + 4 * c]))
        p += 4 + 4 * c
    if not ok:
        print("depends map unreadable; writing an all-empty one")
        depends = [struct.pack("<i", 0)] * dst.export_count
    depends.append(struct.pack("<i", 0))

    out = bytearray(dst.buf)
    out += data
    # name table
    name_off = len(out)
    for s, fl in dst.names:
        enc = s.encode("latin-1") + b"\0"
        out += struct.pack("<i", len(enc)) + enc + fl
    import_off = len(out)
    for e in dst.imports:
        out += e
    export_off = len(out)
    for e in dst.export_raw:
        out += e
    out += entry
    depends_off = len(out)
    for d in depends:
        out += d
    struct.pack_into("<IiiiIiII", out, dst.summary_pos, dst.flags, len(dst.names), name_off, dst.export_count + 1, export_off,
                     len(dst.imports), import_off, depends_off)
    # generations: keep the last generation's counts in step (ExportCount, NameCount, NetObjectCount)
    gen_pos = _generations_pos(dst)
    if gen_pos is not None:
        (gcount,) = struct.unpack_from("<i", out, gen_pos)
        if 0 < gcount < 64:
            last = gen_pos + 4 + 12 * (gcount - 1)
            struct.pack_into("<ii", out, last, dst.export_count + 1, len(dst.names))
    open(out_path, "wb").write(bytes(out))
    print(f"wrote {out_path}: +{len(data)} blob, tables relocated (names {name_off}, imports {import_off}, exports {export_off}, depends {depends_off})")


def _generations_pos(pkg):
    """Offset of the Generations array count in the summary (v832: after guids/thumbnail offsets + GUID)."""
    p = pkg.summary_pos + 32  # flags..depends (8 x 4)
    p += 4 + 4 + 4            # ImportExportGuidsOffset, ImportGuidsCount, ExportGuidsCount
    p += 4                    # ThumbnailTableOffset
    p += 16                   # package GUID
    return p


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2], sys.argv[3])
