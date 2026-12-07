"""
Copy exports from another (decompressed) package into ours, remapping names
and object references; the part of UPK Explorer's import we can drive from a
script, for objects made of tagged properties (attributes, initialization
definitions, special moves, behaviors ...).

    python upk_copy_exports.py <ours.upk> <source.upk> <out.upk> <path> [<path> ...] [--children] [--rename=old=new,...]
                               [--remap-imports=GD_Cork_ClassMods=GD_ClassMods,...]

Requires the tables-at-EOF layout (digijack_shadercache.py). For every path
(and, with --children, everything under it) the export entry and its data
are appended: class / outer / archetype re-pointed to our objects (imports
copied from the source with their outer chain when we lack them), every
FName in the tagged block re-indexed, every object reference mapped by path
(copied objects, then our exports, then our imports; else None with a note).
--remap-imports rewrites the leading package of IMPORT paths before they are
resolved (TPS's GD_Cork_* base packages are BL2's GD_*: same objects, other name).
Bytes after the tagged block (native tails) are copied verbatim; run
upk_fix_bpd_tails.py afterwards for BehaviorProviderDefinitions. Missing
outer packages (e.g. D_Attributes.Weapon) are copied too. Sizes never change
(names and references are fixed-width), so the block is patched in place.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg, is_component_class  # noqa: E402
from upk_fix_archetypes import Table, split_fname, tps_export_entry_pos  # noqa: E402

ATOMIC = {"Vector", "Rotator", "Color", "LinearColor", "Vector2D", "Guid", "Quat", "Box", "Matrix", "Plane"}
# names whose element type is ambiguous game-wide (object in one class, int/name in another) but that
# hold objects in everything copied so far; every other 4-byte-per-element array is decided by the
# catalogue upk_object_arrays.py builds from the script packages (object_arrays.json next to this file)
OBJECT_ARRAYS = {"Skills", "Knowledge", "Prioritization", "ValueResolverChain", "ContextResolverChain", "Limits", "Materials",
                 "AnimSets", "DialogGroups", "ResourcePools", "Sockets", "Attachments", "SkillEffects", "ParticleEffects",
                 "Behaviors", "EvaluatorDefinitions", "References", "Children", "LODLevels", "Emitters", "Modules",
                 "SpawnModules", "UpdateModules", "TrackedActiveSkills", "SkillEffectPresentations", "Flags", "Conditions"}
OBJECT_KINDS = {"ObjectProperty", "ClassProperty", "ComponentProperty", "InterfaceProperty"}
# (array name, struct path it sits in) where an OBJECT_ARRAYS name holds ints: an AI tree node's Children are node
# indices (WillowAIDefinition.NodeList[n].Children = [1, 2, 14]). Remapped as objects they became export numbers
# (6573 ...) and BL2's AI tick asserted on the first Wolf (Array.h 605, Wilhelm mod 2026-10-04).
INT_ARRAYS_IN = {("Children", ".NodeList[")}
# (array name, path fragment) where a name the catalogue calls "mixed" holds objects: a GearboxDialogGroup's Nodes are
# its dialog acts (Nodes is an int array elsewhere). Left raw, Wolf's group kept TPS's export 10237 and BL2's load died
# on "Bad export index 10236/9668"; Wilhelm's 58 pointed at random exports (2026-10-07).
OBJECT_ARRAYS_IN = {("Nodes", "DialogGroup")}
# 8-byte-element arrays that hold names: an array of 2n object refs is 8n bytes too, so the list is
# explicit. upk_fix_name_arrays.py keeps the tags found in the port; without them a copied
# BehaviorProviderDefinition.ImplementedCustomEvents came through raw (2026-09-26).
from upk_fix_name_arrays import NAME_ARRAY_TAGS  # noqa: E402
NAME_ARRAYS = {"CustomEvents", "AnimNames", "SocketNames", "BoneNames", "TagNames", "EventNames"} | NAME_ARRAY_TAGS


def _array_catalogue():
    """name -> "object" (every declaration holds objects; struct declarations cannot be 4 bytes per
    element except atomic Color, which the index check below rejects) / "other" / "mixed"."""
    import json
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "object_arrays.json")
    if not os.path.exists(path):
        return {}
    out = {}
    for name, kinds in json.load(open(path)).items():
        if kinds and all(k == "NameProperty" for k in kinds):
            out[name] = "name"                  # array<name> everywhere it is declared (TrackBoneNames ...)
            continue
        obj = [k in OBJECT_KINDS for k in kinds if k != "StructProperty"]
        # names take 8 bytes an element, so a 4-byte-element array declared as names in one class and
        # objects in another (AnimSet.Sequences vs a Sequences name list) can only be the objects
        obj4 = [k in OBJECT_KINDS for k in kinds if k not in ("StructProperty", "NameProperty")]
        out[name] = "object" if obj and all(obj) else "object4" if obj4 and all(obj4) else "other" if not any(obj) else "mixed"
    return out


ARRAY_KINDS = _array_catalogue()


class Copier:
    def __init__(self, ours_path, source_path):
        self.ours = Pkg(ours_path)
        self.src = Pkg(source_path)
        self.tab = Table(self.ours.t)
        self.our_paths = {self.ours.full_path(j + 1): j + 1 for j in range(len(self.ours.exports))}
        self.our_imports = {self.ours.full_path(-(i + 1)): -(i + 1) for i in range(len(self.ours.imports))}
        self.src_paths = {self.src.full_path(j + 1): j + 1 for j in range(len(self.src.exports))}
        self.src_import_by_path = {self.src.full_path(-(i + 1)): i for i in range(len(self.src.imports))}
        n0 = struct.unpack_from("<i", self.src.t, 12)[0]
        self.src_import_off = struct.unpack_from("<IiiiIiIIIiiI", self.src.t, 16 + n0)[6]
        self.new_index = {}        # source path -> our new export index
        self.renames = {}
        self.import_remap = {}     # leading package -> replacement, for import paths
        self.notes = []
        self.added_imports = []
        # copy a source export's missing outers as exports even where we hold that path as an import: without it a
        # copied object hangs under our IMPORT package (BL2's Mati_Dirtkick2 under the FX_Shared_Dirt.Materials
        # import Gaige's file has) and a later namespace rename cannot move it (Wilhelm gate 2b, 2026-10-04)
        self.export_outers = False
        # source path -> our path, for a reference that must land on one of OUR objects instead (Wilhelm's tree root:
        # TPS's PersonalAssistActionSkill, a TPS-only class, -> our copy of Gaige's DeathtrapActionSkill)
        self.aliases = {}

    #; resolution ---------------------------------------------------------
    def src_import_entry(self, i):
        cp, cpn, cn, cnn, pk, nm, ni = struct.unpack_from("<iiiiiii", self.src.t, self.src_import_off + 28 * i)
        return self.src.names[cp], self.src.names[cn], pk, self.src.names[nm] + (f"_{ni - 1}" if ni else "")

    def remap(self, path):
        """The path with its leading package renamed per --remap-imports (identity otherwise)."""
        head, sep, rest = path.partition(".")
        new_head = self.import_remap.get(head)
        return (new_head + sep + rest) if new_head else path

    def resolve_path(self, path, want_import=False):
        """Our index for a source object path (copied, ours, our import, or an import copied from the source)."""
        if path in ("None", ""):
            return 0
        path = self.aliases.get(path, path)
        if path in self.new_index:
            return self.new_index[path]
        mapped = self.remap(path)
        if mapped in self.our_paths:
            return self.our_paths[mapped]
        if mapped in self.our_imports:
            return self.our_imports[mapped]
        if path in self.src_import_by_path:
            cp, cn, outer_idx, name = self.src_import_entry(self.src_import_by_path[path])
            outer_path = self.src.full_path(outer_idx) if outer_idx else "None"
            outer = self.resolve_path(outer_path) if outer_idx else 0
            if outer is None:
                # the import's outer is a package the SOURCE holds as an export stub (DLC startup files
                # carry GD_Soldier_Skills.SkillGradeModifiers etc. that way) -> import the chain
                outer = self.import_package_chain(outer_path)
            if not outer_idx:
                name = mapped                     # a top-level package import: the renamed package itself
            idx = self.tab.add_import(cp, cn, outer, name)
            self.our_imports[mapped] = idx
            self.added_imports.append(f"{mapped} [{cn}]" + (f" (was {path})" if mapped != path else ""))
            return idx
        return None

    def import_package_chain(self, path):
        """Core.Package imports for every level of `path` we lack (renamed per --remap-imports)."""
        mapped = self.remap(path)
        if mapped in self.our_paths:
            return self.our_paths[mapped]
        if mapped in self.our_imports:
            return self.our_imports[mapped]
        head, sep, leaf = mapped.rpartition(".")
        outer = self.import_package_chain(head) if sep else 0
        idx = self.tab.add_import("Core", "Package", outer, leaf)
        self.our_imports[mapped] = idx
        self.added_imports.append(f"{mapped} [Package] (outer chain)")
        return idx

    def map_obj(self, v, where):
        if v == 0:
            return 0
        path = self.src.full_path(v)
        idx = self.resolve_path(path)
        if idx is None:
            self.notes.append(f"{where}: {path} not available here -> None")
            return 0
        return idx

    def map_name(self, at, data):
        idx, num = struct.unpack_from("<ii", data, at)
        struct.pack_into("<ii", data, at, self.tab.ensure_name(self.src.names[idx]), num)

    #; native tails with object refs ---------------------------------------
    def remap_material_tail(self, data, p, end, where, cls):
        """Material / MaterialInstanceConstant: the cooked FMaterialResource after the tags is
        `CompileErrors count, TextureDependencyLengthMap count, MaxTextureDependencyLength,
        Id(16), NumUserTexCoords, UniformExpressionTextures (count + object refs), ...`; the
        texture list is what the shaders sample (Tex#i), so those refs are remapped like tags
        (2026-09-14; the Delegation/Merger beam particle's five BL2-copied materials)."""
        if cls.split(".")[-1] not in ("Material", "MaterialInstanceConstant") or p + 36 > end:
            return
        c0, c1, maxdep = struct.unpack_from("<iii", data, p)
        if c0 != 0 or c1 != 0:
            self.notes.append(f"{where}: unexpected material trailer head {c0},{c1}; texture refs left alone")
            return
        q = p + 12 + 16 + 4                                   # Id, NumUserTexCoords
        n, = struct.unpack_from("<i", data, q); q += 4
        if n < 0 or n > 64 or q + 4 * n > end:
            self.notes.append(f"{where}: unexpected texture list count {n}; left alone")
            return
        for k in range(n):
            v, = struct.unpack_from("<i", data, q + 4 * k)
            struct.pack_into("<i", data, q + 4 * k, self.map_obj(v, f"{where}.UniformExpressionTextures[{k}]"))
        if cls.split(".")[-1] == "MaterialInstanceConstant":
            self.remap_static_set(data, q + 4 * n, end, where)

    # FStaticParameterSet: base material id, then switch / component-mask / normal / terrain-weight arrays, each
    # entry an FName + this many bytes (the CV port's cv_shadercache.STATIC_ARRAYS); it ends a static MIC's export
    STATIC_ARRAYS = (24, 36, 21, 24)

    def remap_static_set(self, data, start, end, where):
        """A static-permutation MIC's parameter names (sw_SingleGP_or_DXT5 ...) are FNames of the SOURCE table: left
        raw, BL2 died loading the package with "Bad name index 5304/4925" (BL2's Mati_Dirtkick2, Wilhelm gate 2b,
        2026-10-04). The set is found as the one parse that ends exactly at the export's end."""
        nn = len(self.src.names)
        for p in range(end - 32, start - 1, -1):
            q, entries, ok = p + 16, [], True
            for extra in self.STATIC_ARRAYS:
                if q + 4 > end:
                    ok = False
                    break
                c, = struct.unpack_from("<i", data, q)
                q += 4
                if not 0 <= c <= 64:
                    ok = False
                    break
                for _ in range(c):
                    if q + 8 + extra > end:
                        ok = False
                        break
                    i, num = struct.unpack_from("<ii", data, q)
                    if not (0 < i < nn and 0 <= num < 1000):     # index 0 is never a parameter name (lasers 2026-11-21: a zero bOverride parsed as one more entry left the real names raw)
                        ok = False
                        break
                    entries.append(q)
                    q += 8 + extra
                if not ok:
                    break
            if ok and q == end:
                for at in entries:
                    self.map_name(at, data)
                if entries:
                    self.notes.append(f"{where}: {len(entries)} static parameter name(s) remapped")
                return

    #; tagged block remap (in place, same size) ---------------------------
    def remap_block(self, data, p, end, where):
        s = self.src
        while p + 8 <= end:
            pname = s.names[struct.unpack_from("<i", data, p)[0]]
            self.map_name(p, data)
            if pname == "None":
                return p + 8
            ptype = s.names[struct.unpack_from("<i", data, p + 8)[0]]
            self.map_name(p + 8, data)
            psize, arr = struct.unpack_from("<ii", data, p + 16)
            q = p + 24
            if ptype == "StructProperty":
                sname = s.names[struct.unpack_from("<i", data, q)[0]]
                self.map_name(q, data)
                q += 8
                if sname not in ATOMIC:
                    self.remap_block(data, q, q + psize, where + "." + pname)
                q += psize
            elif ptype == "ByteProperty":
                self.map_name(q, data)          # enum name
                q += 8
                if psize == 8:
                    self.map_name(q, data)      # enum value as a name
                q += psize
            elif ptype == "BoolProperty":
                q += 1
            elif ptype == "NameProperty":
                self.map_name(q, data)
                q += psize
            elif ptype in ("ObjectProperty", "ComponentProperty", "InterfaceProperty"):
                v = struct.unpack_from("<i", data, q)[0]
                struct.pack_into("<i", data, q, self.map_obj(v, where + "." + pname))
                q += psize
            elif ptype == "ArrayProperty":
                count = struct.unpack_from("<i", data, q)[0]
                body, blen = q + 4, psize - 4
                is_struct = False
                if count and blen != 4 * count and blen != 8 * count:
                    try:
                        n0 = s.names[struct.unpack_from("<i", data, body)[0]]
                        t0 = s.names[struct.unpack_from("<i", data, body + 8)[0]]
                        is_struct = n0 == "None" or t0.endswith("Property")
                    except Exception:
                        is_struct = False
                if is_struct:
                    r = body
                    for k in range(count):
                        r = self.remap_block(data, r, body + blen, f"{where}.{pname}[{k}]")
                elif count and blen == 4 * count and any(pname == n and ctx in where for n, ctx in INT_ARRAYS_IN):
                    pass                                    # ints by context (INT_ARRAYS_IN): left as they are
                elif count and blen == 4 * count and (pname in OBJECT_ARRAYS or ARRAY_KINDS.get(pname) in ("object", "object4")
                                                      or any(pname == n and ctx in where for n, ctx in OBJECT_ARRAYS_IN)):
                    vals = [struct.unpack_from("<i", data, body + 4 * k)[0] for k in range(count)]
                    if all(-len(s.imports) <= v <= len(s.exports) for v in vals):
                        for k, v in enumerate(vals):
                            struct.pack_into("<i", data, body + 4 * k, self.map_obj(v, f"{where}.{pname}[{k}]"))
                    else:
                        self.notes.append(f"{where}.{pname}: {count}-element 4-byte array holds out-of-range indices, left raw")
                elif count and blen == 4 * count and ARRAY_KINDS.get(pname) != "other":
                    self.notes.append(f"{where}.{pname}: {count}-element 4-byte array of unknown kind ({ARRAY_KINDS.get(pname, 'not catalogued')}) left raw")
                elif count and blen == 8 * count and count <= 64:
                    # a name array?  every element must be a valid (name index, small number) pair
                    ok = all(0 <= struct.unpack_from("<i", data, body + 8 * k)[0] < len(s.names) and 0 <= struct.unpack_from("<i", data, body + 8 * k + 4)[0] < 64 for k in range(count))
                    # an AnimSet's TrackBoneNames came through raw and crashed the menu with "Bad name
                    # index 8891/6510" (v84, 2026-09-17): the catalogue's name arrays count too
                    if ok and (pname in NAME_ARRAYS or ARRAY_KINDS.get(pname) == "name"):
                        for k in range(count):
                            self.map_name(body + 8 * k, data)
                    elif ok:
                        self.notes.append(f"{where}.{pname}: {count}-element 8-byte array left raw (add to name arrays if it holds names)")
                q += psize
            else:
                q += psize      # Int, Float, Str, Delegate: raw
            p = q
        return p

    #; main -----------------------------------------------------------------
    def copy(self, paths, children=False):
        targets = []
        for path in paths:
            if path not in self.src_paths:
                raise SystemExit(f"{path}: not an export in the source")
            targets.append(path)
            if children:
                targets += [p for p in self.src_paths if p.startswith(path + ".")]
        # outer chain: copy source packages/objects we do not have
        extra = []
        for path in targets:
            parts = path.split(".")
            for k in range(1, len(parts)):
                outer_path = ".".join(parts[:k])
                if (outer_path not in self.our_paths and (self.export_outers or outer_path not in self.our_imports)
                        and outer_path in self.src_paths and outer_path not in targets and outer_path not in extra):
                    extra.append(outer_path)
        targets = sorted(set(targets + extra), key=lambda p: (p.count("."), p))
        skipped = [p for p in targets if p in self.our_paths]
        targets = [p for p in targets if p not in self.our_paths]
        for p in skipped:
            self.notes.append(f"{p}: already present, not copied")
        base_index = self.tab.ec
        for k, path in enumerate(targets):
            self.new_index[path] = base_index + k + 1
        # pass 1: names, imports (tables grow here)
        blobs = []
        for path in targets:
            si = self.src_paths[path]
            cls, sup, outer, name, size, off = self.src.exports[si - 1]
            data = bytearray(self.src.t[off:off + size])
            leaf = self.renames.get(path, path.split(".")[-1])
            base, number = split_fname(leaf)          # 'Foo_3' is FName('Foo', 4): never a literal name string
            self.tab.ensure_name(base)
            hdr = 8 if is_component_class(self.src.class_of(si)) else 4
            # UComponent data starts with TemplateOwnerClass (an object ref, 0 = None in every cooked
            # component) and THEN NetIndex; writing -1 at offset 0 made the ref import #1 (an AkEvent)
            # and BL2 died in package load (v51/bisect A, 2026-09-14). Non-components: NetIndex first.
            struct.pack_into("<i", data, 0, 0 if hdr == 8 else -1)
            if hdr == 8:
                struct.pack_into("<i", data, 4, -1)       # NetIndex
            tag_end = self.remap_block(data, hdr, size, path)
            self.remap_material_tail(data, tag_end, size, path, self.src.class_of(si))
            cls_idx = self.resolve_path(self.src.full_path(cls))
            if cls_idx is None:
                raise SystemExit(f"{path}: class {self.src.full_path(cls)} unavailable")
            outer_path = self.src.full_path(outer) if outer else "None"
            outer_idx = self.resolve_path(outer_path)
            if outer_idx is None:
                raise SystemExit(f"{path}: outer {outer_path} unavailable")
            epos = tps_export_entry_pos(self.src, si)
            arche = struct.unpack_from("<i", self.src.t, epos + 20)[0]
            arche_idx = self.map_obj(arche, path + ".Archetype") if arche else 0
            flags = self.src.t[epos + 24:epos + 32]
            eflags = struct.unpack_from("<I", self.src.t, epos + 40)[0]
            blobs.append((path, (base, number), cls_idx, outer_idx, arche_idx, flags, eflags, bytes(data), size - tag_end))
        # pass 2: entries + data at EOF
        t = self.tab.t
        p = self.tab.eo
        tail_template = None
        for k in range(self.tab.ec):
            ncount = struct.unpack_from("<i", t, p + 44)[0]
            span = 48 + 4 * ncount + 20
            if tail_template is None:
                tail_template = bytes(t[p + 44:p + span])
            p += span
        assert p == len(t), "export table must end the file"
        entries = b""
        base = len(t) + len(blobs) * (48 - 4 + len(tail_template))
        data_out = b""
        for path, (base_name, number), cls_idx, outer_idx, arche_idx, flags, eflags, data, tail_len in blobs:
            name_idx = self.tab.name_index[base_name]
            entry = struct.pack("<iiiii", cls_idx, 0, outer_idx, name_idx, number) + struct.pack("<i", arche_idx) + flags + struct.pack("<iiI", len(data), base + len(data_out), eflags) + tail_template
            entries += entry
            data_out += data
            print(f"  copied {path} [{self.src.class_of(self.src_paths[path]).split('.')[-1]}] as #{self.new_index[path]} ({len(data)} B{', native tail ' + str(tail_len) + ' B' if tail_len else ''})")
        t += entries
        t += data_out
        self.tab.ec += len(blobs)
        self.tab.write_header()
        # generation export count
        n = struct.unpack_from("<i", t, 12)[0]
        gpos = 16 + n + 48 + 16
        gen_count = struct.unpack_from("<i", t, gpos)[0]
        last = gpos + 4 + 12 * (gen_count - 1)
        ge, gn, gnet = struct.unpack_from("<iii", t, last)
        struct.pack_into("<iii", t, last, self.tab.ec, gn, gnet)
        for a in self.added_imports:
            print("  added import", a)
        for n_ in self.notes:
            print("  note:", n_)
        return bytes(t)


def main(ours, source, out, paths, children=False, renames=None, import_remap=None):
    c = Copier(ours, source)
    c.renames = dict(renames or {})
    c.import_remap = dict(import_remap or {})
    data = c.copy(paths, children)
    open(out, "wb").write(data)
    print(f"exports now {c.tab.ec}, imports {c.tab.ic}, names {c.tab.nc}; wrote {out}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    renames = {}
    import_remap = {}
    for a in sys.argv[1:]:
        if a.startswith("--remap-imports="):
            for pair in a[len("--remap-imports="):].split(","):
                old_, new_ = pair.split("=")
                import_remap[old_] = new_
        if a.startswith("--rename="):
            for pair in a[len("--rename="):].split(","):
                old, new = pair.split("=")
                renames[old] = new
    main(args[0], args[1], args[2], args[3:], "--children" in sys.argv, renames, import_remap)
