"""Copy the mod (Enforcer: Wilhelm) into the game's sdk_mods; on a first install, write its settings file as enabled
(mods_base enables a mod at launch only when its settings file says so). The packages are installed by tools/install.py,
which runs this. Gate 1's dev mod (Mods/WilhelmGate) is no longer deployed: its package is retired.

The mod was "Wilhelm" before 0.9.0: sdk_mods/Wilhelm is removed (it would load as a second copy of the mod), and
settings/Wilhelm.json is copied to settings/Enforcer.json when that is missing, before the enabled / parked checks (the
mod's __init__ does the same for players).

    python Mods/deploy_dev.py                     dev install (removes a deployed assets folder: nothing is built)
    python Mods/deploy_dev.py --assets            + the release's deltas/manifest: the player flow on the dev files
    python Mods/deploy_dev.py --assets --fresh    + DLC/Wilhelm deleted: a first launch from the release zip"""
import json
import os
import shutil

import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import gamepaths  # noqa: E402  the game folder itself (MO2 was dropped, 2026-10-08): BL2_GAME, Steam, or the default
GAME = gamepaths.bl2_root()
MODS = ("Enforcer",)
# The release's assets folder (Mods/Enforcer/assets: deltas + manifest, tools/delta_make.py) is NOT deployed by default:
# a dev install is a "no manifest" install, so the mod never rebuilds the files tools/install.py just put in place (the
# Jack mod's lesson: a stale manifest silently rebuilt a hand-patched file back to its old bytes). --assets deploys it
# too, for a test of the player flow, and reports which installed files the game would rebuild.
WITH_ASSETS = "--assets" in sys.argv
# --assets --fresh: a first launch from the release zip -- DLC/Wilhelm (the built game files) and the asset state (TPS
# path, removal marker) are deleted, so the game builds and installs everything itself. Never while the game runs.
# Without --assets the deployed assets folder is removed: back to a dev install (tools/install.py puts the files).
FRESH = "--fresh" in sys.argv
if FRESH and not WITH_ASSETS:
    raise SystemExit("--fresh needs --assets (a fresh player install builds from the deltas)")
if FRESH and gamepaths.game_running():
    raise SystemExit("Borderlands 2 is running: close it first")
DEV_FLAG = "dev.txt"          # sdk_mods/Enforcer/dev.txt: the dev-only console subcommands show (body.py); never shipped
OLD_NAMES = {"Enforcer": "Wilhelm"}      # the folder / settings name before the rename (0.9.0)

for mod in MODS:
    src_dir = os.path.join(HERE, mod)
    sdk_mods = os.path.join(GAME, "sdk_mods")
    dst_dir = os.path.join(sdk_mods, mod)
    parked = os.path.join(sdk_mods, "." + mod)   # bl2-mod-profiles parks an off mod as sdk_mods/.<Mod>
    settings = os.path.join(sdk_mods, "settings", mod + ".json")
    old = OLD_NAMES.get(mod)
    old_parked = False
    if old:
        old_dir = os.path.join(sdk_mods, old)
        # only that exact folder, and only when it is this mod (its character.py beside __init__.py)
        if os.path.isfile(os.path.join(old_dir, "__init__.py")) and os.path.isfile(os.path.join(old_dir, "character.py")):
            shutil.rmtree(old_dir)
            print(f"removed the old {old_dir} (now sdk_mods/{mod})")
        old_parked = os.path.isdir(os.path.join(sdk_mods, "." + old))
        old_settings = os.path.join(sdk_mods, "settings", old + ".json")
        if not os.path.exists(settings) and os.path.isfile(old_settings):
            os.makedirs(os.path.dirname(settings), exist_ok=True)
            shutil.copyfile(old_settings, settings)
            print(f"copied {old_settings} -> {settings}")
    try:
        off = json.load(open(settings, encoding="utf-8")).get("enabled") is False
    except (OSError, ValueError):
        off = False
    # parked already, or a first install while the active profile has it off: an unparked mod is imported (and
    # registers his roster entry) even when disabled
    if not os.path.isdir(dst_dir) and (os.path.isdir(parked) or old_parked or off):
        dst_dir = parked
    os.makedirs(dst_dir, exist_ok=True)
    copied = []
    for name in sorted(os.listdir(src_dir)):
        src = os.path.join(src_dir, name)
        if name.endswith(".py"):
            compile(open(src, encoding="utf-8").read(), src, "exec")      # a failed import = "Unloadable Save Data"
        elif name.endswith(".json"):
            json.load(open(src, encoding="utf-8"))                        # customs_unlocks.json (tools/wilhelm_customs.py)
        else:
            continue
        shutil.copy2(src, os.path.join(dst_dir, name))
        copied.append(name)
    print(f"copied {copied} -> {dst_dir}")
    flag = os.path.join(dst_dir, DEV_FLAG)
    if not os.path.exists(flag):
        with open(flag, "w", encoding="utf-8") as f:
            f.write("dev install: the enforcer command shows its dev-only subcommands\n")
    if not WITH_ASSETS and os.path.isdir(os.path.join(dst_dir, "assets")):
        shutil.rmtree(os.path.join(dst_dir, "assets"))
        print(f"removed {os.path.join(dst_dir, 'assets')} (a dev install: no manifest, the mod builds and removes nothing)")
    if FRESH:
        dlc = os.path.join(GAME, "DLC", "Wilhelm")
        if os.path.isdir(dlc):
            shutil.rmtree(dlc)
            print(f"removed {dlc} (fresh install: the game builds it)")
        for name in ("tps_path.txt", "removed.txt"):
            stale = os.path.join(dst_dir, "assets", name)
            if os.path.isfile(stale):
                os.remove(stale)
                print(f"removed {stale}")
    if WITH_ASSETS and os.path.isdir(os.path.join(src_dir, "assets")):
        import hashlib
        src_assets, dst_assets = os.path.join(src_dir, "assets"), os.path.join(dst_dir, "assets")
        os.makedirs(dst_assets, exist_ok=True)
        keep = set()
        for name in sorted(os.listdir(src_assets)):
            if name.endswith((".delta", ".json", ".bin", ".ini")) and name not in ("tps_path.txt", "removed.txt"):
                keep.add(name)
                shutil.copyfile(os.path.join(src_assets, name), os.path.join(dst_assets, name))
        for name in sorted(os.listdir(dst_assets)):
            if name.endswith(".delta") and name not in keep:
                os.remove(os.path.join(dst_assets, name))
        manifest = json.load(open(os.path.join(src_assets, "assets_manifest.json"), encoding="utf-8"))
        stale = []
        for e in manifest["targets"]:
            p = os.path.join(GAME, *e["path"].split("/"))
            if not os.path.isfile(p) or os.path.getsize(p) != e["size"] or \
                    hashlib.sha1(open(p, "rb").read()).hexdigest() != e["sha1"]:
                stale.append(e["path"])
        print(f"deployed {len(keep)} asset file(s); the game would rebuild {len(stale)} file(s)"
              + (f": {stale[:6]}" if stale else ""))
    if not os.path.exists(settings):
        os.makedirs(os.path.dirname(settings), exist_ok=True)
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"enabled": True}, f, indent=4)
        print(f"wrote {settings} (enabled)")
