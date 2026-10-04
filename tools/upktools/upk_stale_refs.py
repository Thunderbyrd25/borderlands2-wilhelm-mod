"""
Find pointers our .upk still aims at the OLD package names.

Usage:  python upk_stale_refs.py <decompressed.upk>

Every entry in a package's import table is a reference to an object OUTSIDE
the file. After renaming GD_Tulip_DeathTrap -> GD_Doppelganger_DeathTrap (and
friends), any import still naming GD_Tulip_DeathTrap.X is a pointer the rename
did not rewrite. There are two flavours, and this tells them apart:

  STALE   an import GD_Tulip_P.X whose renamed twin GD_Doppelganger_P.X exists
          as an EXPORT in this very file. The pointer should aim at our copy and
          instead aims at Gaige's original (or at nothing, if X only ever
          existed in our file). These are the bugs.
  SHARED  an import GD_Tulip_P.X with no twin here; a genuine reference to
          Gaige's original that we never copied. Usually fine.

For each STALE import it also lists which exports appear to reference it, by
scanning their serialized data for the import's index. That scan is a plain
byte search, so treat it as "probably" rather than proof; confirm in UPK
Explorer before editing.

Format notes (BL2, package version 832 / licensee 46):
  name entry   = FString + uint64 flags
  import entry = ClassPackage(name) ClassName(name) Outer(int32) ObjectName(name)
  export entry = Class Super Outer ObjectName Archetype Flags(u64) SerialSize
                 SerialOffset ExportFlags NetObjectCount [NetObjects...]
                 PackageGuid(16) PackageFlags
"""

import struct
import sys

RENAMED = {
    "GD_Tulip_DeathTrap": "GD_Doppelganger_DeathTrap",
    "GD_Tulip_Mechromancer_Skills": "GD_Doppelganger_Skills",
    "GD_Tulip_Balance_SkillActors": "GD_Doppelganger_Balance_SkillActors",
    "UI_Tulip_SharedSkillIcons_Mech": "UI_Doppelganger_SkillIcons",
}


def read_fstring(buf, pos):
    (n,) = struct.unpack_from("<i", buf, pos)
    pos += 4
    if n == 0:
        return "", pos
    if n < 0:
        raw = buf[pos: pos + (-n) * 2]
        pos += (-n) * 2
        return raw.decode("utf-16-le", "replace").rstrip("\x00"), pos
    raw = buf[pos: pos + n]
    pos += n
    return raw.decode("latin-1", "replace").rstrip("\x00"), pos


def parse(path):
    buf = open(path, "rb").read()
    tag, ver, lic, header_size = struct.unpack_from("<IhhI", buf, 0)
    assert tag == 0x9E2A83C1, "not a UE3 package"
    pos = 12
    _folder, pos = read_fstring(buf, pos)
    (_flags, name_count, name_off, export_count, export_off,
     import_count, import_off) = struct.unpack_from("<IiiiIiI", buf, pos)

    names = []
    p = name_off
    for _ in range(name_count):
        s, p = read_fstring(buf, p)
        p += 8
        names.append(s)

    def name_at(p):
        idx, num = struct.unpack_from("<ii", buf, p)
        s = names[idx]
        return f"{s}_{num - 1}" if num else s

    imports = []
    p = import_off
    for _ in range(import_count):
        class_pkg = name_at(p)
        class_name = name_at(p + 8)
        (outer,) = struct.unpack_from("<i", buf, p + 16)
        obj_name = name_at(p + 20)
        imports.append({"class": class_name, "outer": outer, "name": obj_name})
        p += 28

    exports = []
    p = export_off
    for _ in range(export_count):
        (cls, sup, outer) = struct.unpack_from("<iii", buf, p)
        obj_name = name_at(p + 12)
        (arch,) = struct.unpack_from("<i", buf, p + 20)
        # offsets: Class 0, Super 4, Outer 8, ObjectName 12, Archetype 20,
        # ObjectFlags 24 (u64), SerialSize 32, SerialOffset 36, ExportFlags 40,
        # NetObjectCount 44 -> 48 bytes fixed, then NetObjects, Guid(16), Flags(4)
        (serial_size, serial_off) = struct.unpack_from("<ii", buf, p + 32)
        (net_count,) = struct.unpack_from("<i", buf, p + 44)
        exports.append({"class": cls, "outer": outer, "name": obj_name,
                        "size": serial_size, "off": serial_off})
        p += 48 + 4 * net_count + 16 + 4

    def full_path(index):
        # package index: >0 export (index-1), <0 import (-index-1), 0 none
        parts = []
        guard = 0
        while index != 0 and guard < 32:
            guard += 1
            if index > 0:
                e = exports[index - 1]
                parts.append(e["name"])
                index = e["outer"]
            else:
                i = imports[-index - 1]
                parts.append(i["name"])
                index = i["outer"]
        return ".".join(reversed(parts))

    def class_name_of(index):
        if index > 0:
            return exports[index - 1]["name"]
        if index < 0:
            return imports[-index - 1]["name"]
        return "Class"

    import_paths = [full_path(-(i + 1)) for i in range(len(imports))]
    export_paths = [full_path(i + 1) for i in range(len(exports))]
    export_set = set(export_paths)
    return buf, imports, exports, import_paths, export_paths, export_set, class_name_of


def main(path):
    buf, imports, exports, import_paths, export_paths, export_set, class_name_of = parse(path)

    stale, shared = [], []
    for i, ipath in enumerate(import_paths):
        root = ipath.split(".")[0]
        if root not in RENAMED:
            continue
        twin = RENAMED[root] + ipath[len(root):]
        (stale if twin in export_set else shared).append((i, ipath, twin, imports[i]["class"]))

    print(f"{len(imports)} imports, {len(exports)} exports")
    print(f"{len(stale)} STALE (renamed twin exists here), {len(shared)} SHARED (no twin)\n")

    if stale:
        print("=== STALE; pointers that should aim at our renamed copy ===")
        for i, ipath, twin, cls in stale:
            needle = struct.pack("<i", -(i + 1))
            referrers = []
            for e_index, e in enumerate(exports):
                data = buf[e["off"]: e["off"] + e["size"]]
                if needle in data:
                    referrers.append(export_paths[e_index])
            print(f"\n  [{cls}] {ipath}")
            print(f"      should be -> {twin}")
            if referrers:
                print(f"      referenced by ({len(referrers)}):")
                for r in referrers[:12]:
                    print(f"         {r}")
                if len(referrers) > 12:
                    print(f"         ... and {len(referrers) - 12} more")
            else:
                print("      (no export data references it; may be an outer-only entry)")

    if shared:
        print("\n=== SHARED; references to Gaige's originals with no copy here ===")
        for i, ipath, twin, cls in shared:
            print(f"  [{cls}] {ipath}")


if __name__ == "__main__":
    main(sys.argv[1])
