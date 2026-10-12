"""
Where Borderlands 2 and Borderlands: The Pre-Sequel are on this machine, for the dev tools (install.py, deploy_dev.py,
delta_make.py, build_release.py). Mod Organizer 2 was dropped on 2026-10-08 (mods back in the game folder), so the
tools write to the game root directly and no longer import bl2_layout from another folder.

Order: the environment variables BL2_GAME / TPS_GAME, then Steam's library list (registry + libraryfolders.vdf), then
the defaults below. The player-side builder (Mods/Enforcer/assets.py) has its own, wider lookup (Epic, GOG, a saved
path); this one only has to find the developer's installs.
"""
import os
import re

DEFAULT_BL2 = r"D:\Steam\steamapps\common\Borderlands 2"
DEFAULT_TPS = r"D:\Steam\steamapps\common\BorderlandsPreSequel"
BL2_MARKER = os.path.join("Binaries", "Win32", "Borderlands2.exe")
TPS_MARKER = os.path.join("WillowGame", "CookedPCConsole", "GD_Enforcer_Streaming_SF.upk")


def _steam_libraries() -> list:
    roots = set()
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.add(os.path.normpath(winreg.QueryValueEx(k, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    libs = set(roots)
    for r in list(roots):
        vdf = os.path.join(r, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, encoding="utf-8", errors="replace") as fh:
                for m in re.finditer(r'"path"\s+"([^"]+)"', fh.read()):
                    libs.add(os.path.normpath(m.group(1).replace("\\\\", "\\")))
        except OSError:
            pass
    return sorted(libs)


def _find(env: str, folder: str, marker: str, default: str) -> str:
    v = os.environ.get(env)
    if v:
        if not os.path.isfile(os.path.join(v, marker)):
            raise SystemExit(f"{env}={v} has no {marker}")
        return os.path.normpath(v)
    if os.path.isfile(os.path.join(default, marker)):
        return default
    for lib in _steam_libraries():
        cand = os.path.join(lib, "steamapps", "common", folder)
        if os.path.isfile(os.path.join(cand, marker)):
            return cand
    raise SystemExit(f"{folder} not found: set {env} to its folder")


def bl2_root() -> str:
    """The Borderlands 2 folder (the one with Binaries and WillowGame in it)."""
    return _find("BL2_GAME", "Borderlands 2", BL2_MARKER, DEFAULT_BL2)


def tps_root() -> str:
    return _find("TPS_GAME", "BorderlandsPreSequel", TPS_MARKER, DEFAULT_TPS)


def game_running() -> bool:
    import subprocess
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Borderlands2.exe"], capture_output=True, text=True).stdout
    return "Borderlands2.exe" in out
