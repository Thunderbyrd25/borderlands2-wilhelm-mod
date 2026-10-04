"""
Re-point the Archetype field of imported export entries from the TPS source,
adding the import entries (and names) that the archetypes need.

    python upk_fix_archetypes.py <ours.upk> <tps source.upk> <out.upk> [--dry] [--roots=A,B,...]

UPK Explorer leaves the export table's Archetype index as it was in the source
file ("Bad import index 1088/957" at the menu for the ten that fall outside our
import table; the rest silently point at unrelated imports; a component's
archetype reading as a texture). For every export under the given roots whose
path exists in the source, the archetype is set to our file's index of the
same object path; missing imports are appended to the import table by copying
the source entries (outer chain included). Requires the tables-at-EOF layout
(names -> imports -> exports) that digijack_shadercache.py writes, so no
export data moves.
"""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg  # noqa: E402

NAME_FLAGS = bytes.fromhex("0000000010000700")
DEFAULT_ROOTS = ("GD_Quince_JackClone", "GD_AI_Targeting", "GD_AI_Resources", "GD_Attributes_AI", "GD_Balance_HealthAndDamage.AIParameters")


def split_fname(leaf: str):
    """UE3's FName rule for a display string: a trailing _<digits> (no leading zero, or a bare 0)
    is the name NUMBER, not part of the name; 'ParticleModuleSpawn_14' is ('ParticleModuleSpawn', 15)
    in the tables, and FName('ParticleModuleSpawn_14') built from a path at runtime is the same pair.
    Writing the whole string as the name (what these tools did until 2026-09-15) makes an object
    whose display name matches but whose FName never does: find_object by path fails for it."""
    m = re.match(r"^(.+)_(0|[1-9]\d*)$", leaf)
    if m and int(m.group(2)) < 2 ** 31 - 1:
        return m.group(1), int(m.group(2)) + 1
    return leaf, 0


class Table:
    """Header + raw tables of a package with names -> imports -> exports at EOF."""

    def __init__(self, data: bytes):
        self.t = bytearray(data)
        n = struct.unpack_from("<i", self.t, 12)[0]
        self.hpos = 16 + n
        (self.flags, self.nc, self.no, self.ec, self.eo, self.ic, self.io, self.do, self.go, self.igc, self.egc, self.thumb) = struct.unpack_from("<IiiiIiIIIiiI", self.t, self.hpos)
        self.names = []
        p = self.no
        for _ in range(self.nc):
            ln = struct.unpack_from("<i", self.t, p)[0]
            s = self.t[p + 4:p + 4 + ln - 1].decode("latin1") if ln > 0 else self.t[p + 4:p + 4 - 2 * ln].decode("utf-16-le")[:-1]
            self.names.append(s)
            p += 4 + (ln if ln > 0 else -2 * ln) + 8
        self.name_end = p
        assert self.name_end == self.io and self.io < self.eo, "expected names -> imports -> exports at EOF"
        self.imports = [struct.unpack_from("<iiiiiii", self.t, self.io + 28 * i) for i in range(self.ic)]
        self.import_end = self.io + 28 * self.ic
        assert self.import_end == self.eo, "import table must be directly followed by the export table"
        self.name_index = {s: i for i, s in enumerate(self.names)}

    def ensure_name(self, s):
        if s in self.name_index:
            return self.name_index[s]
        blob = struct.pack("<i", len(s) + 1) + s.encode("latin1") + b"\x00" + NAME_FLAGS
        self.t[self.name_end:self.name_end] = blob
        self.names.append(s)
        self.name_index[s] = len(self.names) - 1
        self.nc += 1
        self.name_end += len(blob)
        self.io += len(blob)
        self.import_end += len(blob)
        self.eo += len(blob)
        return self.name_index[s]

    def add_import(self, class_pkg, class_name, outer, name):
        entry = struct.pack("<iiiiiii", self.ensure_name(class_pkg), 0, self.ensure_name(class_name), 0, outer, self.ensure_name(name), 0)
        self.t[self.import_end:self.import_end] = entry
        self.imports.append(struct.unpack("<iiiiiii", entry))
        self.ic += 1
        self.import_end += 28
        self.eo += 28
        return -self.ic

    def write_header(self):
        struct.pack_into("<IiiiIiIIIiiI", self.t, self.hpos, self.flags, self.nc, self.no, self.ec, self.eo, self.ic, self.io, self.do, self.go, self.igc, self.egc, self.thumb)
        gpos = self.hpos + 48 + 16
        gen_count = struct.unpack_from("<i", self.t, gpos)[0]
        last = gpos + 4 + 12 * (gen_count - 1)
        ge, gn, gnet = struct.unpack_from("<iii", self.t, last)
        struct.pack_into("<iii", self.t, last, ge, self.nc, gnet)


def main(src, tps_path, out, dry=False, roots=DEFAULT_ROOTS):
    tps = Pkg(tps_path)
    ours = Pkg(src)
    tab = Table(ours.t)
    our_paths = {ours.obj_path(j + 1): j + 1 for j in range(len(ours.exports))}
    our_imports = {ours.obj_path(-(i + 1)).replace("(import)", ""): -(i + 1) for i in range(len(ours.imports))}
    tps_paths = {tps.obj_path(j + 1): j + 1 for j in range(len(tps.exports))}
    tps_import_by_path = {tps.obj_path(-(i + 1)).replace("(import)", ""): i for i in range(len(tps.imports))}

    def tps_entry(i):
        cp, cpn, cn, cnn, pk, nm, ni = struct.unpack_from("<iiiiiii", tps.t, tps_import_off + 28 * i)   # ClassPackage(idx,num) ClassName(idx,num) Outer Name(idx,num)
        return tps.names[cp], tps.names[cn], pk, tps.names[nm] + (f"_{ni - 1}" if ni else "")

    n0 = struct.unpack_from("<i", tps.t, 12)[0]
    tps_import_off = struct.unpack_from("<IiiiIiIIIiiI", tps.t, 16 + n0)[6]

    def resolve(path):
        """Our index for a TPS object path; imports copied from the source when missing."""
        if path == "None":
            return 0
        if path in our_paths:
            return our_paths[path]
        if path in our_imports:
            return our_imports[path]
        if path in tps_import_by_path:
            cp, cn, outer_idx, name = tps_entry(tps_import_by_path[path])
            outer_path = tps.obj_path(outer_idx).replace("(import)", "") if outer_idx else "None"
            outer = resolve(outer_path) if outer_idx else 0
            idx = tab.add_import(cp, cn, outer, name)
            our_imports[path] = idx
            added.append(f"{path} [{cn}] outer={outer_path}")
            return idx
        return None

    added = []
    # archetype field: entry offset + 20 (class 4, super 4, outer 4, name 8, then archetype 4)
    fixes = []
    t = ours.t
    eo0 = tab.eo                      # the export table before any name/import growth shifts it
    p = eo0
    for k in range(tab.ec):
        cls, sup, outer, nm, ni, arche, fl, sz, off, ef, ncount = struct.unpack_from("<iiiiiiQiiIi", t, p)
        path = ours.obj_path(k + 1)
        entry_rel = p - eo0
        p += 48 + 4 * ncount + 20
        if path not in tps_paths or not path.startswith(roots):
            continue
        te = tps.exports[tps_paths[path] - 1]
        tps_arche = struct.unpack_from("<i", tps.t, tps_export_entry_pos(tps, tps_paths[path]) + 20)[0]
        want_path = tps.obj_path(tps_arche).replace("(import)", "") if tps_arche else "None"
        have_path = ours.obj_path(arche).replace("(import)", "") if -len(ours.imports) <= arche <= len(ours.exports) and arche else ("None" if arche == 0 else f"<bad {arche}>")
        if want_path == have_path:
            continue
        new_idx = resolve(want_path)
        if new_idx is None:
            fixes.append((entry_rel, 0, path, want_path, "NONE (not in source imports either)"))
        else:
            fixes.append((entry_rel, new_idx, path, want_path, None))
    for entry_rel, new_idx, path, want, note in fixes:
        struct.pack_into("<i", tab.t, tab.eo + entry_rel + 20, new_idx)
        print(f"  {path}: archetype -> {want}" + (f"  !! {note}" if note else ""))
    for a in added:
        print("  added import", a)
    tab.write_header()
    print(f"{len(fixes)} archetype(s) re-pointed, {len(added)} import(s) added, names now {tab.nc}, imports {tab.ic}")
    if not dry:
        open(out, "wb").write(bytes(tab.t))
        print("wrote", out)


def tps_export_entry_pos(pkg, idx):
    """Byte position of export entry idx (1-based) in the source file (entries are variable length)."""
    if not hasattr(pkg, "_entry_pos"):
        n = struct.unpack_from("<i", pkg.t, 12)[0]
        eo = struct.unpack_from("<IiiiIiIIIiiI", pkg.t, 16 + n)[4]
        pos = []
        p = eo
        for _ in range(len(pkg.exports)):
            pos.append(p)
            ncount = struct.unpack_from("<i", pkg.t, p + 44)[0]
            p += 48 + 4 * ncount + 20
        pkg._entry_pos = pos
    return pkg._entry_pos[idx - 1]


if __name__ == "__main__":
    roots = DEFAULT_ROOTS
    for a in sys.argv:
        if a.startswith("--roots="):
            roots = tuple(a.split("=", 1)[1].split(","))
    main(sys.argv[1], sys.argv[2], sys.argv[3], "--dry" in sys.argv, roots)
