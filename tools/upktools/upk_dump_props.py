"""
Print the tagged properties of exports in a decompressed BL2/TPS package, and
(optionally) which exports reference a given object.

    python upk_dump_props.py <package.upk> <object path> [<object path> ...]
    python upk_dump_props.py <package.upk> --refs <object path>
    python upk_dump_props.py <package.upk> --class <ClassName>      (all exports of that class)

Object paths are outer-chain paths as UPK Explorer shows them
(GD_Doppelganger_Skills.Action.ActionSkill_DeathTrap). Arrays of structs are
printed as raw hex when the element type is not known from context; object
references are resolved to paths; enum bytes are shown by name.
"""
import struct
import sys

PROP_ATOMIC_STRUCTS = {"Vector", "Rotator", "Color", "LinearColor", "Vector2D", "Guid", "Quat", "Box", "Matrix", "Plane"}



def is_component_class(cls: str) -> bool:
    """Exports of UComponent subclasses carry an 8-byte header (NetIndex + template ref) instead of 4.
    UE3's Distribution* classes (DistributionFloatConstantCurve, DistributionVectorUniform, ...) ARE
    components, which a name check for "Component" misses; their copies came out shifted by the
    missing 4 bytes (2026-09-14, part_CompoundInterest_Explosion)."""
    leaf = cls.split(".")[-1]
    return leaf in COMPONENT_CLASSES or leaf.endswith("Component") or leaf.startswith("Distribution")


def _component_catalogue():
    """The real set, from the script packages' class hierarchy (upk_component_classes.py): the name
    test misses WillowPointLight, a PointLightComponent, and copied point lights came out
    scrambled (2026-09-26). The name test stays as the fallback for classes not listed."""
    import json
    import os
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "component_classes.json")
    try:
        with open(path) as fh:
            return frozenset(json.load(fh))
    except (OSError, ValueError):
        return frozenset()


COMPONENT_CLASSES = _component_catalogue()


class Pkg:
    def __init__(self, path):
        self.t = t = open(path, "rb").read()
        pos = 12
        _, pos = self.fstring(pos)
        (flags, nc, no, ec, eo, ic, io, do, go, igc, egc, thumb) = struct.unpack_from("<IiiiIiIIIiiI", t, pos)
        self.names = []
        p = no
        for _ in range(nc):
            s, p = self.fstring(p)
            p += 8
            self.names.append(s)
        self.imports = []
        p = io
        for _ in range(ic):
            cp, cpn, cn, cnn, pk, nm, ni = struct.unpack_from("<iiiiiii", t, p)      # ClassPackage(idx,num) ClassName(idx,num) Outer Name(idx,num)
            p += 28
            self.imports.append((self.names[cn], pk, self.names[nm] + (f"_{ni - 1}" if ni else "")))
        self.exports = []
        p = eo
        for _ in range(ec):
            cls, sup, outer, nm, ni, arche, fl, sz, off, ef, ncount = struct.unpack_from("<iiiiiiQiiIi", t, p)
            p += 48 + 4 * ncount + 20
            self.exports.append((cls, sup, outer, self.names[nm] + (f"_{ni - 1}" if ni else ""), sz, off))

    def fstring(self, p):
        n = struct.unpack_from("<i", self.t, p)[0]
        p += 4
        if n < 0:
            return self.t[p:p + (-n) * 2].decode("utf-16-le")[:-1], p + (-n) * 2
        return self.t[p:p + n].decode("latin1")[:-1], p + n

    def fname(self, p):
        idx, num = struct.unpack_from("<ii", self.t, p)
        return self.names[idx] + (f"_{num - 1}" if num else ""), p + 8

    def obj_path(self, i):
        if i == 0:
            return "None"
        if i > 0:
            parts = []
            while i > 0:
                parts.append(self.exports[i - 1][3])
                i = self.exports[i - 1][2]
            return ".".join(reversed(parts))
        parts = []
        while i < 0:
            parts.append(self.imports[-i - 1][2])
            i = self.imports[-i - 1][1]
        return "(import)" + ".".join(reversed(parts))

    def full_path(self, i):
        """Object path walking BOTH tables (an import whose outer is one of our forced-export packages,
        e.g. D_Attributes.HealthResourcePool.HealthMaxValue_Player, prints truncated by obj_path)."""
        parts = []
        while i:
            if i > 0:
                parts.append(self.exports[i - 1][3])
                i = self.exports[i - 1][2]
            else:
                parts.append(self.imports[-i - 1][2])
                i = self.imports[-i - 1][1]
        return ".".join(reversed(parts))

    def class_of(self, i):
        cls = self.exports[i - 1][0]
        return self.obj_path(cls).replace("(import)", "") if cls else "Class"

    def find(self, path, cls=None):
        """Export index of `path`; `cls` (class leaf name) disambiguates a path shared by two exports
        (a Gearbox icon SwfMovie and its packed Texture2D carry the same name in the same group)."""
        for j in range(len(self.exports)):
            if self.obj_path(j + 1) == path and (cls is None or self.class_of(j + 1).split(".")[-1] == cls):
                return j + 1
        raise SystemExit(f"not found: {path}" + (f" [{cls}]" if cls else ""))

    # ---------------------------------------------------------------- properties
    def dump(self, idx, indent="  "):
        cls, sup, outer, name, size, off = self.exports[idx - 1]
        print(f"{self.obj_path(idx)}  [{self.class_of(idx)}]  {size} bytes @ {off}")
        p = off
        if self.class_of(idx) != "Class":
            p += 4                       # NetIndex
            if is_component_class(self.class_of(idx)):
                p += 4                   # UComponent: one more native int before the tags
        end = off + size
        try:
            p = self.props(p, end, indent)
        except Exception as e:  # noqa: BLE001
            print(f"{indent}!! parse stopped: {e!r}")
        if p < end:
            print(f"{indent}.. {end - p} bytes of native data follow")

    def props(self, p, end, indent):
        t = self.t
        while p < end:
            name, p = self.fname(p)
            if name == "None":
                return p
            ptype, p = self.fname(p)
            size, arr = struct.unpack_from("<ii", t, p)
            p += 8
            label = f"{indent}{name}" + (f"[{arr}]" if arr else "")
            if ptype == "StructProperty":
                sname, p = self.fname(p)
                body = p
                if sname in PROP_ATOMIC_STRUCTS:
                    print(f"{label} : {sname} = {self.atomic(sname, body, size)}")
                else:
                    print(f"{label} : struct {sname} {{")
                    try:
                        self.props(body, body + size, indent + "    ")
                    except Exception as e:  # noqa: BLE001
                        print(f"{indent}    !! {e!r} raw={t[body:body + size][:40].hex()}")
                    print(f"{indent}}}")
                p = body + size
            elif ptype == "BoolProperty":
                print(f"{label} = {bool(t[p])}")
                p += 1
            elif ptype == "ByteProperty":
                ename, q = self.fname(p)
                if size == 8:
                    v, _ = self.fname(q)
                    print(f"{label} : {ename} = {v}")
                else:
                    print(f"{label} : byte = {t[q]}")
                p += 8 + size
            elif ptype == "ObjectProperty" or ptype == "ComponentProperty" or ptype == "InterfaceProperty":
                ref = struct.unpack_from("<i", t, p)[0]
                print(f"{label} -> {self.obj_path(ref)}")
                p += size
            elif ptype == "NameProperty":
                v, _ = self.fname(p)
                print(f"{label} = '{v}'")
                p += size
            elif ptype == "StrProperty":
                v, _ = self.fstring(p)
                print(f"{label} = {v!r}")
                p += size
            elif ptype == "FloatProperty":
                print(f"{label} = {struct.unpack_from('<f', t, p)[0]:.4g}")
                p += size
            elif ptype == "IntProperty":
                print(f"{label} = {struct.unpack_from('<i', t, p)[0]}")
                p += size
            elif ptype == "ArrayProperty":
                count = struct.unpack_from("<i", t, p)[0]
                body = p + 4
                blen = size - 4
                if count and blen == 4 * count:
                    refs = struct.unpack_from(f"<{count}i", t, body)
                    shown = [self.obj_path(r) if -len(self.imports) <= r <= len(self.exports) else str(r) for r in refs]
                    print(f"{label} : array[{count}] (4-byte each) = {shown}")
                elif count and blen == 8 * count:
                    vals = []
                    for k in range(count):
                        n2, _ = self.fname(body + 8 * k)
                        vals.append(n2)
                    print(f"{label} : array[{count}] (8-byte each, as names) = {vals}")
                elif count:
                    print(f"{label} : array[{count}] {blen} bytes")
                    self.struct_array(body, body + blen, count, indent + "    ")
                else:
                    print(f"{label} : array[0]")
                p += size
            else:
                print(f"{label} : {ptype} size {size} raw {t[p:p + min(size, 32)].hex()}")
                p += size
        return p

    def struct_array(self, p, end, count, indent):
        """Elements of a struct array: consecutive tagged-property blocks (each ends with None); hex if not."""
        q = p
        for k in range(count):
            try:
                probe_name, _ = self.fname(q)
                probe_type, _ = self.fname(q + 8)
                ok = probe_name == "None" or (probe_type.endswith("Property") and probe_name in self.names)
            except Exception:
                ok = False
            if not ok or q >= end:
                print(f"{indent}[{k}..{count - 1}] raw {self.t[q:end][:48].hex()}{'...' if end - q > 48 else ''}")
                return
            print(f"{indent}[{k}] {{")
            q = self.props(q, end, indent + "    ")
            print(f"{indent}}}")

    def atomic(self, sname, p, size):
        if sname in ("Vector", "Rotator") and size == 12:
            return struct.unpack_from("<fff" if sname == "Vector" else "<iii", self.t, p)
        if sname == "Guid":
            return self.t[p:p + 16].hex()
        return self.t[p:p + size].hex()

    def refs_to(self, idx):
        needle = struct.pack("<i", idx)
        hits = []
        for j, (cls, sup, outer, name, size, off) in enumerate(self.exports):
            data = self.t[off:off + size]
            n = data.count(needle)
            if n:
                hits.append((self.obj_path(j + 1), self.class_of(j + 1), n))
        return hits


if __name__ == "__main__":
    pkg = Pkg(sys.argv[1])
    args = sys.argv[2:]
    if args and args[0] == "--refs":
        target = pkg.find(args[1])
        for path, cls, n in pkg.refs_to(target):
            print(f"  {n}x in {path} [{cls}]")
    elif args and args[0] == "--class":
        for j in range(len(pkg.exports)):
            if pkg.class_of(j + 1) == args[1]:
                pkg.dump(j + 1)
    else:
        for a in args:
            pkg.dump(pkg.find(a))
            print()
