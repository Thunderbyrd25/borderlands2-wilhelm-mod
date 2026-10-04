"""Copy the mod (Wilhelm) into the game's sdk_mods; on a first install, write its settings file as enabled (mods_base
enables a mod at launch only when its settings file says so). The packages are installed by tools/install.py, which
runs this. Gate 1's dev mod (Mods/WilhelmGate) is no longer deployed: its package is retired."""
import json
import os
import shutil

GAME = r"D:\Steam\steamapps\common\Borderlands 2"
HERE = os.path.dirname(os.path.abspath(__file__))
MODS = ("Wilhelm",)

for mod in MODS:
    src_dir = os.path.join(HERE, mod)
    dst_dir = os.path.join(GAME, "sdk_mods", mod)
    parked = os.path.join(GAME, "sdk_mods", "." + mod)   # bl2-mod-profiles parks an off mod as sdk_mods/.<Mod>
    settings = os.path.join(GAME, "sdk_mods", "settings", mod + ".json")
    try:
        off = json.load(open(settings, encoding="utf-8")).get("enabled") is False
    except (OSError, ValueError):
        off = False
    # parked already, or a first install while the active profile has it off: an unparked mod is imported (and
    # registers his roster entry) even when disabled
    if not os.path.isdir(dst_dir) and (os.path.isdir(parked) or off):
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
    settings = os.path.join(GAME, "sdk_mods", "settings", mod + ".json")
    if not os.path.exists(settings):
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"enabled": True}, f, indent=4)
        print(f"wrote {settings} (enabled)")
