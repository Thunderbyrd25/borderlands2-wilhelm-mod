"""
Assemble the Enforcer release (the Jack mod's build_release.py): the SDK mod and its asset deltas, laid out like the
Borderlands 2 folder, so installing is "drop sdk_mods into the game folder". No game file ships: Mods/Enforcer/assets.py
builds them on the player's machine from their own Pre-Sequel (tools/delta_make.py made the deltas).

    python tools/build_release.py [version]          (default: Mods/Enforcer/__init__.py's __version__)

Checks before anything is written:
  - the manifest describes the dev-built files (tools/install.py outputs()): every target's sha1 must match, or the
    deltas are stale (python tools/delta_make.py);
  - every shipped .py compiles (compile(), memory: deploy check), and every module the mod imports is shipped;
  - no shipped file is a game file (.upk / .pck / .tfc / .bnk / .wem / .swf / .gfx), and no shipped byte that is ours
    (a delta's literal bytes, our own files, the recipe) carries a run of TPS content: every TPS source delta_make
    reads is indexed in 64-byte blocks and every literal is probed at every offset; a run of 128+ bytes (delta_make's
    MIN_COPY: anything that long would have been a copy) that is in a TPS file and not just filler fails the build.
Output: release/Enforcer_<version>/ and release/Enforcer_<version>.zip (ignored by git).
"""
import hashlib
import json
import os
import re
import shutil
import struct
import sys
import time
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
MOD = os.path.join(REPO, "Mods", "Enforcer")
ASSETS = os.path.join(MOD, "assets")
sys.path.insert(0, HERE)
import install  # noqa: E402

# per-machine or dev-only files beside the mod: never in a release
DEV_ONLY = ("dev.txt",)                              # dev.txt shows the enforcer command's dev subcommands (body.py)
ASSET_STATE = ("tps_path.txt", "removed.txt")        # written by the mod on the player's machine
GAME_FILE_EXT = (".upk", ".pck", ".tfc", ".bnk", ".wem", ".swf", ".gfx", ".u")
MIN_RUN = 128

README = """Enforcer (Wilhelm) for Borderlands 2, version {version}

Wilhelm the Enforcer from Borderlands: The Pre-Sequel as a playable character in Borderlands 2: his three skill trees,
Wolf and Saint, his class mods, heads and skins.

This download contains none of Wilhelm's game content. It is built on your PC, on the first launch, from your own copy
of Borderlands: The Pre-Sequel, so you need TPS installed (Steam, Epic or GOG, any drive).

INSTALL

1. Install the Borderlands 2 PythonSDK mod manager if you don't have it:
   https://bl-sdk.github.io/willow2-mod-db/

2. Open your Borderlands 2 folder (the one with Binaries and WillowGame in it), for example:
   C:\\Program Files (x86)\\Steam\\steamapps\\common\\Borderlands 2

3. Drop the sdk_mods folder from this download into it.

4. Start the game. The first launch builds Wilhelm's files in the background (about a minute; the console says what it
   is doing) and installs him as soon as they are done: a message says "the Enforcer is ready to play" and he is in the
   character list at the main menu, no restart needed. (If he ever cannot be installed that way, the message asks you
   to restart Borderlands 2 once instead.)

   Wilhelm speaks your game's language and his skill text is translated when your Pre-Sequel has that language.

   Linux: if the console says your Pre-Sequel's files are "another version" (the native Linux Pre-Sequel can be), set
   the Pre-Sequel to use Proton in Steam (Properties > Compatibility) so Steam installs its Windows files, then start
   Borderlands 2 again. "enforcer setup check" lists every file the mod builds from.

   If TPS is not found, open the console and type
   enforcer setup path <your TPS folder>      for example   enforcer setup path D:\\Games\\BorderlandsPreSequel
   then   enforcer setup build

UPDATE

Drop the new sdk_mods folder in over the old one and start the game. Only what changed is rebuilt.

REMOVE

Turn the Enforcer off in the MODS menu: his built game files are deleted right away (files the game has open at that
moment are deleted at the next launch, before it loads anything). Turning it on again rebuilds him, no restart needed.
To uninstall completely, turn it off, close the game and delete sdk_mods\\Enforcer. Your saves are not touched: while
he is off a Wilhelm save shows as "Unloadable" (and if he was the last character you played, the game says "Unloadable
Save Data" once at the main menu); turn the mod back on and it loads again.

CONSOLE

enforcer setup status | path <folder> | build | remove     the built files, the TPS folder, rebuild, uninstall
enforcer setup check                                       compare your Pre-Sequel's files with the release's
enforcer status                                            his class, package, pawn and customizations
enforcer diag on|off                                       diagnostic logging, for bug reports

CREDITS

Made by Isaac.

Wilhelm's character content belongs to Gearbox Software and stays in your copy of Borderlands: The Pre-Sequel; this mod
only describes how to rebuild it for the Borderlands 2 engine. Thanks to the PythonSDK team.
"""


def sha1(path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def runtime_files() -> list:
    """Every module and data file of the mod folder, minus the dev-only ones."""
    out = []
    for name in sorted(os.listdir(MOD)):
        full = os.path.join(MOD, name)
        if os.path.isfile(full) and name.endswith((".py", ".json")) and name not in DEV_ONLY:
            out.append(name)
    return out


def missing_modules(files) -> list:
    shipped = {f[:-3] for f in files if f.endswith(".py")}
    missing = set()
    for f in files:
        if not f.endswith(".py"):
            continue
        with open(os.path.join(MOD, f), encoding="utf-8") as fh:
            text = fh.read()
        for names in re.findall(r"^\s*from \. import ([\w, ]+)", text, re.M):
            for name in (n.strip().split(" as ")[0].strip() for n in names.split(",")):
                if name and name not in shipped:
                    missing.add(f"{name} (imported by {f})")
        for name in re.findall(r"^\s*from \.(\w+) import", text, re.M):
            if name not in shipped:
                missing.add(f"{name} (imported by {f})")
    return sorted(missing)


def delta_literals(path: str) -> list:
    """[(offset in the target, bytes)] of a delta's own bytes."""
    with open(path, "rb") as fh:
        blob = fh.read()
    ops = zlib.decompress(blob[4:])
    out, p, pos = [], 0, 0
    while p < len(ops):
        kind = ops[p]
        p += 1
        if kind == 0x4C:
            n = struct.unpack_from("<I", ops, p)[0]
            p += 4
            out.append((pos, ops[p:p + n]))
            p += n
            pos += n
        else:
            n = struct.unpack_from("<HQI", ops, p)[2]
            p += 14
            pos += n
    return out


def _filler(b: bytes) -> bool:
    """A block too plain to be content: few distinct byte values (zero padding, 0xFF runs, flat colour)."""
    return len(set(b)) <= 4


def _trivial_run(b: bytes) -> bool:
    """A matched run that is not content: a stretch of a name table, flat-colour texture blocks (delta_make)."""
    import delta_make as dm
    return dm.trivial_run(b)


def roster_base_only(m: dict) -> list:
    """The roster files must be buildable from the Pre-Sequel's base game alone (0.9.2: a player without a TPS DLC
    still gets Wilhelm; delta_make.ROSTER_BASE_ONLY). Returns the offending 'target: source' lines."""
    import delta_make as dm
    bad = []
    for t in m["targets"]:
        if t["path"] in dm.ROSTER_BASE_ONLY or t.get("needed"):
            srcs = list(t.get("sources", [])) + list(t.get("input", {}).get("sources", []))
            bad += [f"{t['path']}: {s}" for s in srcs if dm.tps_dlc(s)]
    return bad


def tps_content_check(ours: list) -> list:
    """ours: [(label, bytes)]. Returns ["label @offset: n bytes of <tps file>"] for every run of MIN_RUN+ bytes that is
    in a TPS source. Sources are indexed a group at a time to keep memory bounded."""
    import delta_make as dm
    sids = [sid for sid, v in dm.SOURCES.items() if v[0] == "tps" and v[2] != "pck"]
    loaded = []
    for sid in sids:
        try:
            loaded.append(dm.Source(sid, *dm.SOURCES[sid]))
        except FileNotFoundError:
            continue
    for rel, chunks in sorted(dm.tfc_references(loaded, dm.texture_names(install.outputs())).items()):
        loaded.append(dm.Source("tps:" + rel, "tps", [rel], "tfc", chunks))
    for sid, picks in dm.pck_picks(install.outputs()).items():
        store, rels, kind = dm.SOURCES[sid]
        loaded.append(dm.Source(sid, store, rels, kind, picks))
    found = []
    batch, size = [], 0
    for s in loaded + [None]:
        if s is not None:
            batch.append(s)
            size += len(s.data)
            if size < 200 << 20:
                continue
        if not batch:
            break
        index = dm.Index(batch)
        for label, data in ours:
            p = 0
            while p + dm.BLOCK <= len(data):
                block = data[p:p + dm.BLOCK]
                hit = None if _filler(block) else index.best(data, p, 0)
                if hit is None:
                    p += 1
                    continue
                si, start, soff, n = hit
                if n >= MIN_RUN and not _trivial_run(data[start:start + n]):
                    found.append(f"{label} @{start}: {n} bytes of {batch[si].rels[0]}")
                p = start + n
        del index
        batch, size = [], 0
    return found


def main(version: str) -> None:
    t0 = time.time()
    manifest_path = os.path.join(ASSETS, "assets_manifest.json")
    if not os.path.isfile(manifest_path):
        raise SystemExit("run python tools/delta_make.py first (no Mods/Enforcer/assets/assets_manifest.json)")
    with open(manifest_path, encoding="utf-8") as fh:
        m = json.load(fh)
    built = dict(install.outputs())
    stale = [t["path"] for t in m["targets"]
             if t["path"] not in built or os.path.getsize(built[t["path"]]) != t["size"] or sha1(built[t["path"]]) != t["sha1"]]
    extra = sorted(set(built) - {t["path"] for t in m["targets"]})
    if stale or extra:
        raise SystemExit(f"the deltas do not describe the dev-built files (python tools/delta_make.py): "
                         f"stale {stale[:5]}, not described {extra[:5]}")
    dlc_bound = roster_base_only(m)
    if dlc_bound:
        raise SystemExit("roster files read Pre-Sequel DLC files (python tools/delta_make.py): " + "; ".join(dlc_bound[:5]))
    files = runtime_files()
    for f in files:
        if f.endswith(".py"):
            with open(os.path.join(MOD, f), encoding="utf-8") as fh:
                compile(fh.read(), f, "exec")
        else:
            with open(os.path.join(MOD, f), encoding="utf-8") as fh:
                json.load(fh)
    unlisted = missing_modules(files)
    if unlisted:
        raise SystemExit("modules imported by the mod but not in its folder: " + ", ".join(unlisted))
    ship = [(f"sdk_mods/Enforcer/{f}", os.path.join(MOD, f)) for f in files]
    referenced = {"assets_manifest.json"}
    for t in m["targets"]:
        for k in ("file", "delta", "recipe_file"):
            if k in t:
                referenced.add(t[k])
        if "input" in t:
            referenced.add(t["input"]["delta"])
    for name in sorted(os.listdir(ASSETS)):
        if name in ASSET_STATE:
            continue
        if name not in referenced:
            raise SystemExit(f"assets/{name} is not named by the manifest (left over? run python tools/delta_make.py)")
        ship.append((f"sdk_mods/Enforcer/assets/{name}", os.path.join(ASSETS, name)))
    missing = sorted(referenced - set(os.listdir(ASSETS)))
    if missing:
        raise SystemExit(f"the manifest names assets that are not there: {missing[:5]}")
    bad = [rel for rel, _ in ship if rel.lower().endswith(GAME_FILE_EXT)]
    if bad:
        raise SystemExit(f"game files in the release: {bad[:5]}")

    # what of the shipped bytes is ours: delta literals, own files, the recipe, the manifest
    ours = []
    for rel, src in ship:
        if rel.endswith(".delta"):
            ours += [(f"{os.path.basename(rel)}+{off}", lit) for off, lit in delta_literals(src) if len(lit) >= MIN_RUN]
        elif "/assets/" in rel:
            with open(src, "rb") as fh:
                ours.append((os.path.basename(rel), fh.read()))
    print(f"TPS content check: {sum(len(b) for _, b in ours) / 1e6:.1f} MB of our own bytes against every TPS source ...", flush=True)
    found = tps_content_check(ours)
    if found:
        for line in found[:20]:
            print("   " + line)
        raise SystemExit(f"{len(found)} run(s) of TPS content in the release's own bytes: the deltas must copy them")
    print("   no TPS content outside the copy operations")

    out = os.path.join(REPO, "release", f"Enforcer_{version}")
    if os.path.exists(out):
        shutil.rmtree(out)
    lines, total = [], 0
    for rel, src in ship:
        dst = os.path.join(out, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        size = os.path.getsize(dst)
        total += size
        lines.append(f"new {size:>12}  {sha1(dst)}  {rel.replace('/', chr(92))}")
    with open(os.path.join(out, "ENFORCER-README.txt"), "w", newline="\r\n", encoding="utf-8") as fh:
        fh.write(README.format(version=version))
    made = "\n".join(f"built {t['size']:>11}  {t['sha1']}  {t['path'].replace('/', chr(92))}" for t in m["targets"])
    # named after the mod like the readme: a bare MANIFEST.txt in the game folder overwrote (or was overwritten by)
    # another character mod's (the Athena mod's, a player's report 2026-10-13)
    with open(os.path.join(out, "ENFORCER-MANIFEST.txt"), "w", newline="\r\n", encoding="utf-8") as fh:
        fh.write(f"# Enforcer {version}. Columns: kind, bytes, sha1, path relative to the Borderlands 2 folder\n"
                 f"# {len(lines)} files in this download, {total} bytes; the 'built' files are made on your PC by the mod\n"
                 + "\n".join(lines) + "\n" + made + "\n")
    zpath = out + ".zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, _dirs, names in os.walk(out):
            for n in sorted(names):
                full = os.path.join(root, n)
                z.write(full, os.path.relpath(full, out))
    print(f"{len(lines)} files, {total / 1e6:.1f} MB -> {out}\nzip: {zpath} ({os.path.getsize(zpath) / 1e6:.2f} MB); "
          f"{len(m['targets'])} game files ({sum(t['size'] for t in m['targets']) / 1e6:.0f} MB) built on the player's PC; "
          f"{time.time() - t0:.0f}s")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        ver = sys.argv[1]
    else:
        with open(os.path.join(MOD, "__init__.py"), encoding="utf-8") as _fh:
            ver = re.search(r'__version__ = "([^"]+)"', _fh.read()).group(1)
    main(ver)
