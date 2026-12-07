"""
Enforcer: Wilhelm (Borderlands: The Pre-Sequel's Enforcer) as a Borderlands 2 character, built on Gaige. The mod was
called "Wilhelm" before 0.9.0 (sdk_mods/Wilhelm, settings/Wilhelm.json, the `wilhelm` command: see _migrate_settings
and body.py's alias); the character, his packages and every object a save names keep "Wilhelm".

character.py: Wilhelm on the character select (a DLC character, package id 28, his class a copy of Gaige's on his own
pawn). package.py: GD_Wilhelm_SF (his pawn, body, animations, default head and skin) loaded by path from DLC/Wilhelm.
customs.py: his heads and skins as customizations of his own. classmods.py: his class mods (TPS's set and the BL2-only
slots). body.py: the switch guard and the `enforcer` command (alias `wilhelm`).
menucam.py: his Quick Change cameras (TPS's Customization_Definition_Wilhelm) and TPS's menu camera offset on his class.
vehicles.py: his seated poses in vehicles and on turrets (Axton's crew sets under his pawn's name).
His three TPS trees, Wolf and Saint on Gaige's action-skill slot (docs/wilhelm-port.md).
diag.py: the "Diagnostic logging" setting and `enforcer perf`. recall.py: hold the action key to recall the drones.
assets.py: the release's player-side build of his game files from the player's own Pre-Sequel (deltas + manifest in
assets/, uirecipe.py / uipkg.py for GD_Wilhelm_UI); setup.py: installing them without a restart when the mod is on,
removing them when it is turned off, and `enforcer setup`.
"""
import os
import shutil
import traceback

import unrealsdk
from mods_base import build_mod

from . import audio, body, character, classmods, customs, cybercommando, diag, dreadnought, elements, hud, hunterkiller, melee, menucam, package, progression, reactions, recall, saint, saves, setup, throw, vehicles, voice, wolf

__author__ = "Isaac"
__version__ = "0.9.3"

HOOKS = (character.HOOKS + package.HOOKS + customs.HOOKS + body.HOOKS + wolf.HOOKS + audio.HOOKS + saint.HOOKS
         + menucam.HOOKS + hud.HOOKS + voice.HOOKS + throw.HOOKS + reactions.HOOKS + melee.HOOKS + hunterkiller.HOOKS
         + progression.HOOKS + cybercommando.HOOKS + elements.HOOKS + classmods.HOOKS + dreadnought.HOOKS
         + recall.HOOKS + vehicles.HOOKS)
diag.instrument(HOOKS + dreadnought.GATE_HOOKS + wolf.GATE_HOOKS)      # `enforcer perf` counts every hook; before the mod enables them

_importing = [True]


def _on_enable() -> None:
    """Registration with the mod (2026-10-11; the Jack mod's __init__ tail): at import when it is enabled (the menu
    checks the last save before any hook of ours fires, and a Wilhelm save needs his PackageDef, id 28, and roster entry
    by then), and again when the player turns it on in MODS. A mod turned off puts nothing on the roster."""
    why = "import" if _importing[0] else "mod enabled"
    if not _importing[0]:
        diag.always("mod enabled: registering Wilhelm")
    package._state.pop("first_retired", None)          # its PostRender hook is back with the mod's hooks
    setup.on_enable(_importing[0])                     # a release install builds what is missing (no restart)
    character.safe_register(why)
    saves.on_enable(_importing[0])                     # his parked saves back (now, or once his files are built)


def _on_disable() -> None:
    """Turned off in MODS: Wolf and Saint retired as at a skill end, his roster tiles removed (body.retire_all,
    character.unregister); the hooks went off with the mod."""
    try:
        diag.always(f"mod disabled: {body.retire_all('mod disabled')}; {character.unregister('mod disabled')}")
    except Exception:  # noqa: BLE001
        diag.always("mod disabled: retiring failed: " + traceback.format_exc().splitlines()[-1])
    try:
        setup.on_disable()          # a release install removes his built files (what is open: at the next launch)
    except Exception:  # noqa: BLE001
        diag.always("mod disabled: removing his files failed: " + traceback.format_exc().splitlines()[-1])
    try:
        saves.on_disable(setup._automated_disable())   # his saves out of SaveData: no "Unloadable" save or popup
    except Exception:  # noqa: BLE001
        diag.always("mod disabled: parking his saves failed: " + traceback.format_exc().splitlines()[-1])


def _migrate_settings() -> None:
    """The mod was "Wilhelm" before 0.9.0, and mods_base names the settings file after the module (settings/<package
    name>.json): a player's settings/Wilhelm.json (enabled or not, skill point settings, diagnostic logging) is copied to
    Enforcer.json once, when Enforcer.json does not exist yet. Before build_mod, which loads the file, and so before the
    first-launch check below, which enables the mod only when the file is missing: a player who had him off stays off.
    The old file is left in place (harmless: no mod of that name loads it)."""
    try:
        try:
            from mods_base.settings import SETTINGS_DIR
            settings_dir = str(SETTINGS_DIR)
        except Exception:  # noqa: BLE001  an older mods_base: the same folder, beside the mods
            settings_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings")
        new = os.path.join(settings_dir, __name__.split(".")[-1] + ".json")
        old = os.path.join(settings_dir, "Wilhelm.json")
        if os.path.normcase(new) != os.path.normcase(old) and not os.path.exists(new) and os.path.isfile(old):
            shutil.copyfile(old, new)
            diag.always(f"settings: {old} copied to {new} (the mod's old name)")
    except Exception:  # noqa: BLE001
        diag.always("settings migration failed: " + traceback.format_exc().splitlines()[-1])


_migrate_settings()
# The release builds his game files from the player's own Pre-Sequel (assets.py; setup.py runs it): planned before
# build_mod, whose enable starts the build and registers him (character.files_ready asks setup). The DLC compat pass
# hooks are on whether the mod is or not (audio.ALWAYS_ON_HOOKS: our folder never shows as corrupt DLC).
setup.startup()
audio.enable_always_on()
saves.enable_always_on()          # the main menu's default save never names a parked save of his (saves.py)

_mod = build_mod(
    name="Enforcer",
    description="Wilhelm the Enforcer from Borderlands: The Pre-Sequel as a playable character in Borderlands 2.",
    hooks=HOOKS,
    options=[*progression.make_options(), customs.make_option(), cybercommando.make_fist_option(),
             voice.make_breathing_option(), diag.make_option()],
    on_enable=_on_enable,
    on_disable=_on_disable,
)
progression.settings_ready()      # after build_mod has loaded the saved values (their callbacks must not refund)

# On for a fresh install (memory: a new SDK mod is not auto-enabled; the Jack mod's tail): mods_base enables a mod at
# launch only when its settings file says it was enabled last time, and a new install has none, so the first launch
# sat with every hook off and no Wilhelm on the roster. Enabling writes the file: a player who turns him off stays off.
try:
    if _mod.settings_file is not None and not _mod.settings_file.exists() and not _mod.is_enabled:
        _mod.enable()
        diag.always("first launch: mod enabled")
except Exception:  # noqa: BLE001
    diag.always("first-launch enable failed: " + traceback.format_exc().splitlines()[-1])
setup.after_import(_mod.is_enabled)      # the mod off at launch: what is left of his files goes now
saves.after_import(_mod.is_enabled)      # and his saves are parked (left over, or put back by Steam Cloud)
_importing[0] = False
unrealsdk.logging.info(f"{character.TAG} Enforcer {__version__} loaded (Wilhelm; enabled {_mod.is_enabled})")
