"""
Install Wilhelm into Borderlands 2: the built packages into the mod's own DLC folder, DLC/Wilhelm/Compat/Content (the
Zane mod's rule, 2026-09-29: nothing of a mod in BL2's own folders; the mod loads them by full path), the SDK mod into
sdk_mods. Never while the game runs: a package the running game has loaded streams its texture mips from file
offsets, so overwriting it mid-session mixes old and new data.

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
import sys as _sys
_sys.path.insert(0, r"C:\Users\Isaac\Documents\bl2-mo2")
import bl2_layout  # noqa: E402  our mods install through Mod Organizer 2 (2026-10-08)
GAME = bl2_layout.mod_root("Wilhelm")   # the mod's MO2 folder (laid out like the game root)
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
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Borderlands2.exe"], capture_output=True, text=True).stdout
    return "Borderlands2.exe" in out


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
