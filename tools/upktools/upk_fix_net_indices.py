"""
Give every object of our packages a NetIndex the package map can serve, and every inner package a
net-object count that covers them.

    python upk_fix_net_indices.py [--dry] [--only=A,B] [--stock <file-or-dir> ...] <package.upk> ...

--only limits the rewrite to the named top-level packages. Run WITHOUT it against an untouched
copy of the file first: on a stock Borderlands 2 Startup.upk this reports 11 stock packages it
would renumber (EngineMaterials, UI_CharacterPortraits, the GD_Weap_* ...), because a Gearbox
icon SwfMovie and its packed Texture2D share an object path and the stock match misses one of
the pair. Those are false positives, and rewriting them changes the stock file's replication;
--only keeps the fix to the packages the build actually added.

A replicated reference is (package, NetIndex); the NetIndex is the first int of an export's data
(the second for components), and the inner package's GenerationNetObjectCount in the export table
is the budget it must stay under. Cooked files carry the source package's numbering. Our copies
kept whatever their source had: TPS numbering for TPS objects (Pawn_DigiJack is 2589 under a budget
of 104), -1 for everything our tools cloned (all the customization definitions), and nothing at all
for tool-made packages. A joining client then cannot receive the Digi-Jacks, the heads, the class
mods (Nucleus two-instance test, 2026-09-17).

Rules, per top-level package export P of the file:
  * P is one of ours (no stock file has it): valid, unique indices stay; -1 and duplicates get the
    next free numbers from the budget upward; the budget becomes max + 1.
  * P is a stock package (the stock scan found it): an object the stock file also has takes the
    stock file's index (the in-memory object is shared with the stock file, so the numbers must
    agree); an object only we put there gets a number from 100000 up, far above any stock budget,
    so it can never collide with a stock object; the budget becomes max(stock, max + 1).
The export table is rewritten in place at the end of the file (upk_relayout.py layout).
"""
import glob
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import upk_find_refs  # noqa: E402
from upk_decompress import fstring_len  # noqa: E402
from upk_dump_props import Pkg, is_component_class  # noqa: E402

GAME = r"D:\Steam\steamapps\common\Borderlands 2"
# every DLC's cooked content plus the base game's non-map packages (maps are the *_P / *_Combat /
# *_Dynamic ... files and hold nothing a package of ours was built from)
DEFAULT_STOCK = sorted(glob.glob(os.path.join(GAME, "DLC", "*", "Compat", "Content"))) + [os.path.join(GAME, "WillowGame", "CookedPCConsole")]
MAP_SUFFIXES = ("_P.upk", "_Combat.upk", "_Dynamic.upk", "_Audio.upk", "_Light.upk", "_Mission.upk", "_FX.upk", "_Skybox.upk", "_Cinematic.upk",
                "_Terrain.upk", "_Anim.upk", "_Geo.upk", "_Env.upk", "_Vehicles.upk", "_Game.upk", "_Lighting.upk", "_Ambient.upk", "_Snow.upk")
OURS_PREFIXES = ("CD_Doppelganger_", "Doppelganger_", "GD_Doppelganger_", "GuidCache_doppelganger")
EXTRA_BASE = 100000
WORK = os.path.join(os.environ.get("TEMP", "."), "doppel_netindex")


class Table:
    """A decompressed package's export table, with each object's NetIndex position and top-level package."""

    def __init__(self, path):
        self.path = path
        self.k = Pkg(path)
        t = self.t = self.k.t
        p0 = fstring_len(t, 12)
        self.p0 = p0
        self.ec, self.eo = struct.unpack_from("<2i", t, p0 + 12)
        self.rows = []
        p = self.eo
        for i in range(1, self.ec + 1):
            row = list(struct.unpack_from("<iiiiiiIIiiIi", t, p))
            ngen = row[-1]
            gens = list(struct.unpack_from(f"<{ngen}i", t, p + 48))
            p += 48 + 4 * ngen
            guid = bytes(t[p:p + 16])
            pkgflags = struct.unpack_from("<I", t, p + 16)[0]
            p += 20
            self.rows.append({"row": row, "gens": gens, "guid": guid, "pkgflags": pkgflags})
        self.table_end = p
        self.tops = [self._top(i) for i in range(1, self.ec + 1)]

    def _top(self, i):
        while True:
            outer = self.k.exports[i - 1][2]
            if outer <= 0:
                return i
            i = outer

    def is_package(self, i):
        return self.k.class_of(i).endswith("Package")

    def netindex_pos(self, i):
        _, _, _, _, size, off = self.k.exports[i - 1]
        need = 8 if is_component_class(self.k.class_of(i)) else 4
        if size < need:
            return None
        return off + need - 4

    def netindex(self, i):
        pos = self.netindex_pos(i)
        return None if pos is None else struct.unpack_from("<i", self.t, pos)[0]

    def objects_of(self, top):
        """Exports under top-level package export `top`, the package itself excluded."""
        return [i for i in range(1, self.ec + 1) if self.tops[i - 1] == top and i != top]

    def export_table_bytes(self):
        out = bytearray()
        for r in self.rows:
            row = list(r["row"])
            row[-1] = len(r["gens"])
            out += struct.pack("<iiiiiiIIiiIi", *row) + struct.pack(f"<{len(r['gens'])}i", *r["gens"]) + r["guid"] + struct.pack("<I", r["pkgflags"])
        return bytes(out)


def stock_scan(sources):
    """name -> (budget, {object path: NetIndex}) for every top-level package of the stock files given
    (a directory means all its .upk files, ours excluded)."""
    files = []
    for s in sources:
        if os.path.isdir(s):
            files += [f for f in sorted(glob.glob(os.path.join(s, "*.upk")))
                      if not os.path.basename(f).startswith(OURS_PREFIXES) and not f.endswith(MAP_SUFFIXES) and os.path.getsize(f) < 40 << 20]
        elif os.path.isfile(s):
            files.append(s)
    os.makedirs(WORK, exist_ok=True)
    stock = {}
    print(f"stock scan: {len(files)} files")
    for f in files:
        tmp = os.path.join(WORK, "stock_" + os.path.basename(f))
        try:
            open(tmp, "wb").write(upk_find_refs.inflate(f))
            tb = Table(tmp)
        except Exception as e:  # noqa: BLE001
            print(f"  stock scan: {os.path.basename(f)} skipped ({e})")
            continue
        for i in range(1, tb.ec + 1):
            if tb.k.exports[i - 1][2] == 0 and tb.is_package(i):
                name = tb.k.obj_path(i)
                budget = tb.rows[i - 1]["gens"][-1] if tb.rows[i - 1]["gens"] else 0
                entry = stock.setdefault(name, [0, {}])
                entry[0] = max(entry[0], budget)
                for j in tb.objects_of(i):
                    ni = tb.netindex(j)
                    if ni is not None and ni >= 0:
                        entry[1].setdefault(tb.k.obj_path(j), ni)
    return stock


def fix(path, stock, dry=False, only=None):
    tb = Table(path)
    t = bytearray(tb.t)
    if tb.table_end < max(off + sz for (_, _, _, _, sz, off) in tb.k.exports):
        raise SystemExit(f"{path}: export table is not at the end of the file; run upk_relayout.py first")
    writes = []          # (position, value)
    report = []
    for top in range(1, tb.ec + 1):
        if tb.k.exports[top - 1][2] != 0 or not tb.is_package(top):
            continue
        name = tb.k.obj_path(top)
        objs = [i for i in tb.objects_of(top) if tb.netindex_pos(i) is not None]
        if only is not None and name not in only:
            continue
        gens = tb.rows[top - 1]["gens"]
        budget = gens[-1] if gens else 0
        used = set()
        changed = 0
        if name in stock:
            sbudget, spaths = stock[name]
            nxt = EXTRA_BASE
            for i in objs:
                pth = tb.k.obj_path(i)
                cur = tb.netindex(i)
                if pth in spaths:
                    want = spaths[pth]
                else:
                    want = nxt
                    nxt += 1
                if want in used:
                    want = nxt
                    nxt += 1
                used.add(want)
                if cur != want:
                    writes.append((tb.netindex_pos(i), want))
                    changed += 1
            new_budget = max(sbudget, budget, (max(used) + 1) if used else 0)
        else:
            nxt = budget
            pending = []
            for i in objs:
                cur = tb.netindex(i)
                if cur is not None and cur >= 0 and cur not in used:
                    used.add(cur)
                else:
                    pending.append(i)
            for i in pending:
                while nxt in used:
                    nxt += 1
                used.add(nxt)
                writes.append((tb.netindex_pos(i), nxt))
                changed += 1
                nxt += 1
            new_budget = max(budget, (max(used) + 1) if used else 0)
        if new_budget != budget or not gens:
            tb.rows[top - 1]["gens"] = [new_budget]
        report.append((name, len(objs), changed, budget, new_budget, name in stock))
    if dry:
        return report
    for pos, val in writes:
        struct.pack_into("<i", t, pos, val)
    table = tb.export_table_bytes()
    t[tb.eo:tb.table_end] = table
    # anything that sat after the table (the depends table, if it is at the end) moves with it
    delta = len(table) - (tb.table_end - tb.eo)
    if delta:
        p0 = tb.p0
        dep = struct.unpack_from("<i", t, p0 + 28)[0]
        if dep > tb.eo:
            struct.pack_into("<i", t, p0 + 28, dep + delta)
    open(path, "wb").write(bytes(t))
    check = Table(path)
    from build_customs import tag_problems
    problems = tag_problems(check.k)
    if problems:
        raise SystemExit(f"{path}: broken after rewrite: {problems[0]}")
    return report


def main(argv):
    dry = "--dry" in argv
    only = next((set(a.split("=", 1)[1].split(",")) for a in argv if a.startswith("--only=")), None)
    sources, files = [], []
    it = iter(a for a in argv if a != "--dry" and not a.startswith("--only="))
    for a in it:
        if a == "--stock":
            sources.append(next(it))
        else:
            files.append(a)
    stock = stock_scan(sources or DEFAULT_STOCK)
    print(f"stock: {len(stock)} package names from the scan")
    for f in files:
        report = fix(f, stock, dry, only)
        touched = [r for r in report if r[2] or r[3] != r[4]]
        print(f"{os.path.basename(f)}: {len(report)} packages, {len(touched)} changed" + (" (dry)" if dry else ""))
        for name, n, changed, old, new, is_stock in touched:
            print(f"    {name:36s} {'stock' if is_stock else 'ours ':5s} objects {n:5d}  renumbered {changed:5d}  budget {old} -> {new}")


if __name__ == "__main__":
    main(sys.argv[1:])
