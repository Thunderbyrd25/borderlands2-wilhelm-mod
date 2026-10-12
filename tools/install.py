"""
Install the Enforcer mod (Wilhelm) into Borderlands 2: the built packages into the mod's own DLC folder,
DLC/Wilhelm/Compat/Content (the Zane mod's rule, 2026-09-29: nothing of a mod in BL2's own folders; the mod loads them
by full path), the SDK mod into sdk_mods/Enforcer (Mods/deploy_dev.py; it removes the pre-0.9.0 sdk_mods/Wilhelm
and carries settings/Wilhelm.json over to Enforcer.json). Never while the game runs: a package the running game has
loaded streams its texture mips from file offsets, so overwriting it mid-session mixes old and new data.

    python tools/install.py [--wait]      --wait: poll until Borderlands 2 has exited, then install
"""
import glob
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gamepaths  # noqa: E402  the game folder itself (MO2 was dropped, 2026-10-08): BL2_GAME, Steam, or the default
GAME = gamepaths.bl2_root()
DEST = os.path.join(GAME, "DLC", "Wilhelm", "Compat", "Content")
# one package per head and skin (tools/wilhelm_customs.py), loaded by the mod when the game asks for one, and the
# definitions / unlock items package beside them, loaded at the first frame
CUSTOMS = os.path.join(REPO, "work", "customs", "out")
SHIPPED = (os.path.join(REPO, "work", "package", "GD_Wilhelm_SF.upk"), os.path.join(CUSTOMS, "GD_Wilhelm_Customs.upk"),
           os.path.join(REPO, "work", "ui", "GD_Wilhelm_UI.upk"))         # his roster art (tools/wilhelm_ui.py)
# his sound (tools/wilhelm_audio.py): Audio packs, contver.bin and Config/WillowDlc.ini beside Content
AUDIO = os.path.join(REPO, "work", "audio", "Compat")
RETIRED = ("GD_WilhelmGate_SF",)      # gate 1's dev package: its objects share paths with GD_Wilhelm_SF's


def game_running() -> bool:
    return gamepaths.game_running()


def outputs() -> list:
    """[(path relative to the game folder, built file)] for every game file the install writes: what delta_make.py
    describes and what the player-side builder (Mods/Enforcer/assets.py) makes, in the same layout."""
    content = "DLC/Wilhelm/Compat/Content/"
    out = [(content + os.path.basename(src), src) for src in SHIPPED if os.path.exists(src)]
    out += [(content + os.path.basename(p), p) for p in sorted(glob.glob(os.path.join(CUSTOMS, "CD_Wilhelm_*_SF.upk")))]
    if os.path.isdir(AUDIO):
        for d, _, files in os.walk(AUDIO):
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(d, f), AUDIO).replace(os.sep, "/")
                out.append(("DLC/Wilhelm/Compat/" + rel, os.path.join(d, f)))
    return out


def install() -> None:
    if game_running():
        raise SystemExit("Borderlands 2 is running: close it first (or pass --wait)")
    os.makedirs(DEST, exist_ok=True)
    for stem in RETIRED:
        old = os.path.join(DEST, stem + ".upk")
        if os.path.exists(old):
            os.remove(old)
            print(f"removed the retired {stem}.upk")
    for src in SHIPPED:
        if not os.path.exists(src):
            print(f"{src} not built: skipped")
            continue
        shutil.copyfile(src, os.path.join(DEST, os.path.basename(src)))
        print(f"installed {os.path.basename(src)} ({os.path.getsize(src):,} B) -> {DEST}")
    built = glob.glob(os.path.join(CUSTOMS, "CD_Wilhelm_*_SF.upk"))
    wanted = {os.path.basename(p) for p in built}
    for old in glob.glob(os.path.join(DEST, "CD_Wilhelm_*_SF.upk")):
        if os.path.basename(old) not in wanted:
            os.remove(old)
            print(f"removed {os.path.basename(old)}")
    for p in sorted(built):
        shutil.copyfile(p, os.path.join(DEST, os.path.basename(p)))
    if built:
        print(f"installed {len(built)} head / skin packages")
    if os.path.isdir(AUDIO):
        compat = os.path.dirname(DEST)
        n = 0
        for d, _, files in os.walk(AUDIO):
            out = os.path.join(compat, os.path.relpath(d, AUDIO))
            os.makedirs(out, exist_ok=True)
            for f in files:
                shutil.copyfile(os.path.join(d, f), os.path.join(out, f))
                n += 1
        print(f"installed his audio folder ({n} files) -> {compat}")
    subprocess.run([sys.executable, os.path.join(REPO, "Mods", "deploy_dev.py")], check=True)


if __name__ == "__main__":
    if game_running() and "--wait" in sys.argv:
        print("waiting for Borderlands 2 to exit ...", flush=True)
        while game_running():
            time.sleep(5)
        time.sleep(3)
    install()
