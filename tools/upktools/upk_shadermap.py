"""Read a SeekFreeShaderCache: shaders by GUID, material maps with their shader references.

A material map's body, measured against M_FX_Inspire_Rainbow's: two ints, then the reference count,
then that many 32-byte (FName shaderType, GUID shaderId, FName shaderType) triples, then the
friendly name. Scanning the region for 16-byte windows that happen to match a GUID does not work;
it only ever finds references whose shader carries no code.

The version token inside a shader body is the D3D9 one written little endian, so ps_3_0 is the
bytes 00 03 ff ff, not ff ff 03 00. Searching for the latter matches part of the constant table
instead and reports shaders as codeless when they are not.

    python shadermap.py <decompressed.upk> [material name]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_import_shadercache import Package, CACHE_EXPORT_NAME  # noqa: E402

END = struct.pack("<I", 0x0000FFFF)
MAGICS = {b"\x00\x03\xff\xff": "ps_3_0", b"\x00\x03\xfe\xff": "vs_3_0",
          b"\x00\x02\xff\xff": "ps_2_0", b"\x00\x02\xfe\xff": "vs_2_0"}


class Cache:
    def __init__(self, path):
        self.pkg = Package(path)
        e = self.pkg.exports[self.pkg.find_export(CACHE_EXPORT_NAME)]
        self.base = e["off"]
        self.b = bytes(self.pkg.buf[e["off"]:e["off"] + e["size"]])
        self._parse()

    def name(self, p):
        i, n = struct.unpack_from("<ii", self.b, p)
        return self.pkg.names[i][0] + (f"_{n - 1}" if n else ""), p + 8

    def _parse(self):
        b = self.b
        p = 4
        _, p = self.name(p)
        p += 5
        (n,) = struct.unpack_from("<i", b, p); p += 4
        for _ in range(n):
            _, p = self.name(p); p += 4
        (ns,) = struct.unpack_from("<i", b, p); p += 4
        self.shaders = {}
        for _ in range(ns):
            t, p = self.name(p)
            guid = bytes(b[p:p + 16]); p += 16
            (end,) = struct.unpack_from("<i", b, p); p += 4
            end -= self.base
            self.shaders[guid] = {"type": t, "start": p, "end": end}
            p = end
        (m,) = struct.unpack_from("<i", b, p); p += 4
        for _ in range(m):
            _, p = self.name(p); p += 4
        (nm,) = struct.unpack_from("<i", b, p); p += 4
        self.maps = []
        for _ in range(nm):
            base = bytes(b[p:p + 16]); p += 16
            for _arr, step in (("s", 24), ("m", 36), ("n", 21), ("t", 24)):
                (c,) = struct.unpack_from("<i", b, p); p += 4
                for _k in range(c):
                    _, p = self.name(p); p += step
            p += 12
            (end,) = struct.unpack_from("<i", b, p); p += 4
            end -= self.base
            self.maps.append(self._map_body(base, p, end))
            p = end

    def _map_body(self, base, start, end):
        b, p = self.b, start
        # measured against the rainbow map: two ints, then the count, then
        # (FName type, GUID, FName type) triples of 32 bytes each
        p += 8
        (nrefs,) = struct.unpack_from("<i", b, p); p += 4
        refs = []
        ok = 0 <= nrefs <= 4096
        if ok:
            for _ in range(nrefs):
                if p + 32 > end:
                    ok = False
                    break
                t, p = self.name(p)
                guid = bytes(b[p:p + 16]); p += 16
                t2, p = self.name(p)
                refs.append({"type": t, "guid": guid, "vf": t2})
        if not ok:
            refs = []
        # the friendly name is the first readable ASCII run in the region
        text = b[start:end]
        best = b""
        run = bytearray()
        for ch in text:
            if 32 <= ch < 127:
                run.append(ch)
            else:
                if len(run) > len(best):
                    best = bytes(run)
                run = bytearray()
        if len(run) > len(best):
            best = bytes(run)
        return {"base": base, "start": start, "end": end, "refs": refs, "name": best.decode("ascii", "replace")}

    def code(self, guid):
        sh = self.shaders.get(guid)
        if not sh:
            return None, None
        body = self.b[sh["start"]:sh["end"]]
        for i in range(len(body) - 4):
            kind = MAGICS.get(body[i:i + 4])
            if kind:
                j = body.find(END, i)
                return kind, body[i:j + 4]
        return None, None


if __name__ == "__main__":
    c = Cache(sys.argv[1])
    coded = sum(1 for g in c.shaders if c.code(g)[1])
    print(f"{len(c.shaders)} shaders ({coded} with bytecode), {len(c.maps)} material maps")
    want = sys.argv[2] if len(sys.argv) > 2 else None
    for mm in c.maps:
        if want and want not in mm["name"]:
            continue
        print(f"\n{mm['name'][:70]}  ({len(mm['refs'])} refs)")
        for r in mm["refs"]:
            kind, code = c.code(r["guid"])
            mark = f"{kind}, {len(code)}B" if code else "no code here"
            print(f"   {r['type'][:56]:56} {mark}")
            if code and "--asm" in sys.argv:
                import d3d9shader
                print(d3d9shader.disassemble(code))
