import ctypes, struct
from ctypes import wintypes

_d3dx = ctypes.WinDLL(r"C:\Windows\System32\d3dx9_43.dll")

class ID3DXBufferVtbl(ctypes.Structure):
    _fields_ = [("QueryInterface", ctypes.c_void_p), ("AddRef", ctypes.c_void_p), ("Release", ctypes.c_void_p),
                ("GetBufferPointer", ctypes.c_void_p), ("GetBufferSize", ctypes.c_void_p)]
class ID3DXBuffer(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(ID3DXBufferVtbl))]

def disassemble(code: bytes, comments=False) -> str:
    buf = ctypes.POINTER(ID3DXBuffer)()
    fn = _d3dx.D3DXDisassembleShader
    fn.argtypes = [ctypes.c_char_p, wintypes.BOOL, ctypes.c_char_p, ctypes.POINTER(ctypes.POINTER(ID3DXBuffer))]
    fn.restype = ctypes.c_long
    hr = fn(code, comments, None, ctypes.byref(buf))
    if hr != 0:
        raise RuntimeError(f"D3DXDisassembleShader failed 0x{hr & 0xffffffff:08x}")
    vt = buf.contents.lpVtbl.contents
    getptr = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vt.GetBufferPointer)
    getsize = ctypes.WINFUNCTYPE(ctypes.c_uint, ctypes.c_void_p)(vt.GetBufferSize)
    ptr, size = getptr(buf), getsize(buf)
    text = ctypes.string_at(ptr, size).rstrip(b"\0").decode("ascii", "replace")
    ctypes.WINFUNCTYPE(ctypes.c_uint, ctypes.c_void_p)(vt.Release)(buf)
    return text

def parse_ctab(code: bytes):
    """Return list of (name, regset, regindex, regcount) from the shader's CTAB comment."""
    # tokens: version dword, then instruction tokens; comment token 0xFFFE with length
    out = []
    i = 4
    while i + 4 <= len(code):
        tok, = struct.unpack_from("<I", code, i)
        if tok == 0x0000FFFF:
            break
        if (tok & 0xFFFF) == 0xFFFE:
            n = (tok >> 16) & 0x7FFF
            blob = code[i + 4: i + 4 + n * 4]
            if blob[:4] == b"CTAB":
                size, creator, version, constants, cinfo, flags, target = struct.unpack_from("<7I", blob, 4)
                for k in range(constants):
                    name_off, regset, regidx, regcnt, _res, typeinfo, defval = struct.unpack_from("<IHHHHII", blob, cinfo + 20 * k)
                    name = blob[name_off: blob.index(b"\0", name_off)].decode()
                    out.append((name, regset, regidx, regcnt))
            i += 4 + n * 4
            continue
        i += 4
    return out

def shader_code(body: bytes):
    """BL2 FShader body: 2 bytes, int codesize, code..., then parameter bindings."""
    size, = struct.unpack_from("<i", body, 2)
    return body[6: 6 + size], body[6 + size:]


def assemble(text: str) -> bytes:
    shader = ctypes.POINTER(ID3DXBuffer)()
    errors = ctypes.POINTER(ID3DXBuffer)()
    fn = _d3dx.D3DXAssembleShader
    fn.argtypes = [ctypes.c_char_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                   ctypes.POINTER(ctypes.POINTER(ID3DXBuffer)), ctypes.POINTER(ctypes.POINTER(ID3DXBuffer))]
    fn.restype = ctypes.c_long
    src = text.encode("ascii")
    hr = fn(src, len(src), None, None, 0, ctypes.byref(shader), ctypes.byref(errors))
    def _read(buf):
        vt = buf.contents.lpVtbl.contents
        getptr = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vt.GetBufferPointer)
        getsize = ctypes.WINFUNCTYPE(ctypes.c_uint, ctypes.c_void_p)(vt.GetBufferSize)
        data = ctypes.string_at(getptr(buf), getsize(buf))
        ctypes.WINFUNCTYPE(ctypes.c_uint, ctypes.c_void_p)(vt.Release)(buf)
        return data
    if hr != 0:
        msg = _read(errors).rstrip(b"\0").decode("ascii", "replace") if errors else ""
        raise RuntimeError(f"D3DXAssembleShader failed 0x{hr & 0xffffffff:08x}: {msg}")
    return _read(shader)


def strip_comments(code: bytes) -> bytes:
    """Drop comment tokens (CTAB etc.) so two bytecodes can be compared."""
    out = bytearray(code[:4])
    i = 4
    while i + 4 <= len(code):
        tok, = struct.unpack_from("<I", code, i)
        if (tok & 0xFFFF) == 0xFFFE:
            n = (tok >> 16) & 0x7FFF
            i += 4 + n * 4
            continue
        out += code[i:i + 4]
        i += 4
    return bytes(out)
