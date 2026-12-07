"""
`enforcer setup fingerprint`: what the player's Pre-Sequel files hold, without any of their content (2026-10-14).

For a player whose build fails on another version of the Pre-Sequel (the native Linux port, the Epic Handsome
Collection): for every Pre-Sequel package the release builds from, its header fields, a hash of its name table and of
its import table, and one line per object: path, class, size, sha1 of its data. Names and hashes only; the player
sends sdk_mods/enforcer_fingerprint.txt.gz, the developer compares it with the same file made from the release's own
Pre-Sequel (python Mods/Enforcer/fingerprint.py <Pre-Sequel folder> <out.txt.gz>; tools/fingerprint_diff.py). It says
whether the other version differs only in how its files are laid out (tables, order: buildable object by object) or
in the objects themselves.
"""
import gzip
import hashlib
import json
import os
import struct
import sys
import time

try:
    from . import pace, sourceview, upkinflate
except ImportError:                                   # run as a plain script (the developer's side)
    import sourceview
    import upkinflate
    pace = None

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "assets", "assets_manifest.json")
CACHE_CHUNKS = 6
BLOCK_CLASSES = ("Material", "MaterialInstanceConstant")   # the classes a re-cook regenerates bytes in (tools/volatile.py)


def _fname(names, t, p):
    i, n = struct.unpack_from("<ii", t, p)
    base = names[i] if 0 <= i < len(names) else f"?{i}"
    return base if n == 0 else f"{base}_{n - 1}"


def tables(view) -> dict:
    """Names, imports and exports of a package from its own summary (virtual space)."""
    head = view.read(0, 1 << 16)
    p0 = upkinflate.fstring_len(head, 12)
    _flags, n_names, o_names, n_exp, o_exp, n_imp, o_imp, o_dep = struct.unpack_from("<Iiiiiiii", head, p0)
    end = max(o_names, o_exp, o_imp, o_dep)
    t = view.read(0, end + 72 * n_exp + 4096 if o_dep <= max(o_exp, o_imp) else end)
    names, p = [], o_names
    for _ in range(n_names):
        n = struct.unpack_from("<i", t, p)[0]
        if n < 0:
            s = t[p + 4:p + 4 - 2 * n].decode("utf-16-le", "replace").rstrip("\0")
        else:
            s = t[p + 4:p + 4 + n].decode("latin-1").rstrip("\0")
        names.append(s)
        p = upkinflate.fstring_len(t, p) + 8
    imports, p = [], o_imp
    for _ in range(n_imp):
        cpkg, cname = _fname(names, t, p), _fname(names, t, p + 8)
        outer = struct.unpack_from("<i", t, p + 16)[0]
        imports.append((cpkg, cname, outer, _fname(names, t, p + 20)))
        p += 28
    exports, p = [], o_exp
    for _ in range(n_exp):
        cls, sup, outer = struct.unpack_from("<iii", t, p)
        name = _fname(names, t, p + 12)
        size, off = struct.unpack_from("<ii", t, p + 32)
        nnet = struct.unpack_from("<i", t, p + 44)[0]
        exports.append((cls, outer, name, size, off))
        p += 68 + 4 * max(0, nnet)
    return {"names": names, "imports": imports, "exports": exports}


def _paths(tb) -> tuple:
    imp, exp = tb["imports"], tb["exports"]
    memo = {}

    def path(i):
        if i == 0:
            return ""
        if i in memo:
            return memo[i]
        if i > 0 and i <= len(exp):
            outer, name = exp[i - 1][1], exp[i - 1][2]
        elif i < 0 and -i <= len(imp):
            outer, name = imp[-i - 1][2], imp[-i - 1][3]
        else:
            return f"?{i}"
        memo[i] = name                                  # a cycle ends here rather than recursing forever
        up = path(outer) if outer != i else ""
        memo[i] = f"{up}.{name}" if up else name
        return memo[i]

    def cls(i):
        if i == 0:
            return "Class"
        return path(i).rsplit(".", 1)[-1]
    return path, cls


def object_list(view) -> list:
    """[(virtual offset, size, key, class)] of a package's exports with data, in export order. key: the object's path,
    with "#n" after it for the n-th repeat of a path (delta_make.py's manifest "objects" and the builder's lookup by
    path in whatever layout the player's file has, assets.py)."""
    tb = tables(view)
    path_of, cls_of = _paths(tb)
    seen, out = {}, []
    for k, (c, _outer, _name, size, off) in enumerate(tb["exports"]):
        p = path_of(k + 1)
        n = seen.get(p, 0)
        seen[p] = n + 1
        if size > 0:
            out.append((off, size, p if n == 0 else f"{p}#{n}", cls_of(c)))
    return out


def fingerprint_file(path: str) -> list:
    view = sourceview.PackageView(path)
    try:
        tb = tables(view)
        path_of, cls_of = _paths(tb)
        f = view.fields or {}
        lines = [f"F {f.get('version')} engine {f.get('engine')} cooker {f.get('cooker')} compression "
                 f"{f.get('compression')} guid {f.get('guid')} size {os.path.getsize(path)} names {len(tb['names'])} "
                 f"imports {len(tb['imports'])} exports {len(tb['exports'])}",
                 "N " + hashlib.sha1("\n".join(tb["names"]).encode("utf-8")).hexdigest()[:16],
                 "I " + hashlib.sha1("\n".join(path_of(-(k + 1)) + "|" + i[1]
                                               for k, i in enumerate(tb["imports"])).encode("utf-8")).hexdigest()[:16]]
        cache = {}
        for k, (c, _outer, _name, size, off) in enumerate(tb["exports"]):
            if pace is not None:
                pace.checkpoint()                     # inside a paced build (assets.py): the game keeps its frames
            data = view.read(off, size, cache) if size > 0 else b""
            while len(cache) > CACHE_CHUNKS:
                cache.pop(next(iter(cache)))
            lines.append(f"E {path_of(k + 1)} {cls_of(c)} {size} {hashlib.sha1(data).hexdigest()[:16]}")
            if cls_of(c) in BLOCK_CLASSES:
                # where in the object another cook differs: 16-byte blocks, 4 hex digits of each one's sha1
                lines.append(f"B {path_of(k + 1)} " + "".join(hashlib.sha1(data[q:q + 16]).hexdigest()[:4]
                                                         for q in range(0, len(data), 16)))
        return lines
    finally:
        view.close()


def sources(manifest: dict) -> list:
    return sorted({e["paths"][0] for e in manifest["sources"].values()
                   if e.get("store") == "tps" and e.get("kind", "package") == "package"})


def run(tps_root: str, out_path: str, manifest: dict | None = None, ci_path=None) -> str:
    """Writes the fingerprint; returns a one-line summary."""
    if manifest is None:
        with open(MANIFEST, encoding="utf-8") as fh:
            manifest = json.load(fh)
    t0 = time.perf_counter()
    done, missing, failed = 0, [], []
    with gzip.open(out_path, "wt", encoding="utf-8") as out:
        out.write(f"# enforcer fingerprint 2; Pre-Sequel {tps_root}; platform {sys.platform}\n")
        for rel in sources(manifest):
            full = ci_path(tps_root, *rel.split("/")) if ci_path else os.path.join(tps_root, *rel.split("/"))
            if not full or not os.path.isfile(full):
                missing.append(rel)
                out.write(f"P {rel}\nX missing\n")
                continue
            out.write(f"P {rel}\n")
            try:
                for line in fingerprint_file(full):
                    out.write(line + "\n")
                done += 1
            except Exception as e:  # noqa: BLE001
                failed.append(rel)
                out.write(f"X {type(e).__name__}: {e}\n")
    return (f"{done} Pre-Sequel files fingerprinted in {time.perf_counter() - t0:.0f} s"
            + (f", {len(missing)} missing" if missing else "") + (f", {len(failed)} unreadable" if failed else "")
            + f": {out_path}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit("python fingerprint.py <Pre-Sequel folder> <out.txt.gz> [assets_manifest.json]")
    man = None
    if len(sys.argv) > 3:
        with open(sys.argv[3], encoding="utf-8") as fh:
            man = json.load(fh)
    print(run(sys.argv[1], sys.argv[2], man))
