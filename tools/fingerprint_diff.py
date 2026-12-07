"""
Compare two `enforcer setup fingerprint` files (Mods/Enforcer/fingerprint.py): the release's Pre-Sequel against a
player's (native Linux, Epic, GOG...). Per Pre-Sequel file: header fields that differ, whether the name and import
tables are the same, and its objects: same data, other data (same path), only on one side. The verdict says whether
the other version could be built object by object (every object we copy has the same data, only tables / layout
differ) or not.

    python tools/fingerprint_diff.py work/fingerprint_windows.txt.gz <player's enforcer_fingerprint.txt.gz> [--all]

(--all lists every differing object; default: the first 12 a file.)
"""
import collections
import gzip
import sys


def load(path: str) -> dict:
    files, cur = {}, None
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            kind, _, rest = line.partition(" ")
            if kind == "P":
                cur = files.setdefault(rest, {"F": None, "N": None, "I": None, "X": None, "E": {}, "B": {}})
            elif cur is None:
                continue
            elif kind in ("F", "N", "I", "X"):
                cur[kind] = rest
            elif kind == "B":                               # fingerprint 2: 16-byte block hashes of a material
                path_, blocks = rest.rsplit(" ", 1)
                cur["B"][path_] = blocks
            elif kind == "E":
                path_, cls, size, digest = rest.rsplit(" ", 3)
                cur["E"][path_] = (cls, int(size), digest)
    return files


def header(f: str | None) -> dict:
    if not f:
        return {}
    w = f.split()
    out = {"version": w[0]}
    for k in range(1, len(w) - 1, 2):
        out[w[k]] = w[k + 1]
    return out


def blocks_differing(a: str | None, b: str | None) -> str:
    """'; differs at 1400-1416, 2446-2831' from two fingerprint-2 block lists (4 hex digits per 16 bytes)."""
    if not a or not b:
        return ""
    runs, start = [], None
    n = max(len(a), len(b)) // 4
    for k in range(n + 1):
        diff = k < n and a[4 * k:4 * k + 4] != b[4 * k:4 * k + 4]
        if diff and start is None:
            start = k
        elif not diff and start is not None:
            runs.append(f"{16 * start}-{16 * k}")
            start = None
    return "; differs at " + ", ".join(runs) if runs else ""


def main(a_path: str, b_path: str, show_all: bool) -> None:
    a, b = load(a_path), load(b_path)
    totals = collections.Counter()
    for rel in sorted(set(a) | set(b)):
        fa, fb = a.get(rel), b.get(rel)
        if fa is None or fb is None or fa["X"] or fb["X"]:
            print(f"== {rel}: " + ("missing in the release's" if fa is None else "missing in theirs" if fb is None
                                    else f"unreadable ({fa['X'] or fb['X']})"))
            totals["files unreadable / missing"] += 1
            continue
        ha, hb = header(fa["F"]), header(fb["F"])
        hdiff = {k: (ha.get(k), hb.get(k)) for k in ("version", "engine", "cooker", "guid", "names", "imports", "exports")
                 if ha.get(k) != hb.get(k)}
        ea, eb = fa["E"], fb["E"]
        same = [p for p in ea if p in eb and ea[p][2] == eb[p][2]]
        other = [p for p in ea if p in eb and ea[p][2] != eb[p][2]]
        only_a = [p for p in ea if p not in eb]
        only_b = [p for p in eb if p not in ea]
        if not hdiff and not other and not only_a and not only_b:
            totals["files identical"] += 1
            continue
        verdict = ("objects identical, layout differs" if not other and not only_a
                   else "objects differ")
        totals[verdict] += 1
        totals["objects with other data"] += len(other)
        totals["objects only in the release's"] += len(only_a)
        print(f"== {rel}: {verdict}")
        if hdiff:
            print("   header: " + ", ".join(f"{k} {x} -> {y}" for k, (x, y) in hdiff.items()))
        print(f"   names table {'same' if fa['N'] == fb['N'] else 'differs'}, imports {'same' if fa['I'] == fb['I'] else 'differ'}; "
              f"objects: {len(same)} same, {len(other)} other data, {len(only_a)} only in the release's, "
              f"{len(only_b)} only in theirs")
        by_cls = collections.Counter(ea[p][0] for p in other)
        if by_cls:
            print("   other data by class: " + ", ".join(f"{c} {n}" for c, n in by_cls.most_common(10)))
        for p in (other if show_all else other[:12]):
            print(f"     ~ {p} [{ea[p][0]}] {ea[p][1]} -> {eb[p][1]} B" + blocks_differing(fa["B"].get(p), fb["B"].get(p)))
        for p in (only_a if show_all else only_a[:6]):
            print(f"     - {p} [{ea[p][0]}]")
    print("\n" + "; ".join(f"{k}: {v}" for k, v in totals.items()))
    if totals["objects differ"] == 0 and totals["files unreadable / missing"] == 0:
        print("VERDICT: every object matches - an object-by-object build would work for this version")
    else:
        print("VERDICT: some objects differ - see the files above (same-size changes are usually name / import "
              "indices: the tables were renumbered; other sizes are real content changes)")


if __name__ == "__main__":
    args = [x for x in sys.argv[1:] if not x.startswith("--")]
    if len(args) != 2:
        sys.exit(__doc__)
    main(args[0], args[1], "--all" in sys.argv)
