# Enforcer for Borderlands 2

Wilhelm (the Enforcer from Borderlands: The Pre-Sequel) as a playable character in Borderlands 2, on the PythonSDK,
built with the research and tools from the Doppelganger (Jack) mod: on Gaige's class, as a DLC character of his own.

The SDK mod is **Enforcer** (like the Jack mod's "Doppelganger" and the Nisha mod's "Lawbringer"); the character is
Wilhelm. Console: `enforcer ...` (`enforcer` alone lists the subcommands; `wilhelm ...` still works). Its settings are
`sdk_mods/settings/Enforcer.json` (an older `Wilhelm.json` is copied over on the first load), its diagnostic log
`sdk_mods/enforcer_diag.log`.

Status: in development. His body, heads and skins, sound, Wolf and Saint, his three skill trees and his class mods are
in; co-op and the release build are next. See `docs/wilhelm-port.md`.

## Layout

- `docs/wilhelm-port.md`: what Wilhelm is made of in the Pre-Sequel, what carries over from Jack, decisions, gates.
- `reference/wilhelm-skills.md`: his three trees, tier by tier, with TPS's own text (generated).
- `tools/wilhelm_inventory.py`: inflates his TPS package and BL2's script packages into `work/`, writes
  `work/inventory.txt` (objects, the classes BL2 lacks) and the skills reference.
- `tools/wilhelm_gate.py`, `wilhelm_package.py`, `wilhelm_customs.py`, `wilhelm_ui.py`, `wilhelm_audio.py`: build
  `GD_Wilhelm_SF`, his heads and skins, his roster art and his sound.
- `tools/install.py`: the packages into `DLC/Wilhelm/Compat/Content`, then `Mods/deploy_dev.py` (never while the game
  runs).
- `tools/upktools/`: the Jack mod's package tools, forked.
- `Mods/Enforcer/`: the SDK mod. `Mods/deploy_dev.py` copies it to `sdk_mods/Enforcer` (and removes an old
  `sdk_mods/Wilhelm`). `Mods/WilhelmGate/` is gate 1's retired dev mod, no longer deployed.
- `work/`: build and recon outputs, not in git.

Nothing from the Pre-Sequel ships: like Jack's, a release builds Wilhelm's files on the player's machine from their own
copy. The release flow (memory: rerun delta_make after any package change):

1. Build and test as usual (`tools/wilhelm_*.py`, `tools/install.py`). `tools/wilhelm_ui.py` also records its recipe
   (`work/ui/ui_recipe.json` + `.bin`).
2. `python tools/delta_make.py`: `Mods/Enforcer/assets/` -- one delta per game file against the player's TPS / BL2 DLC
   files, the UI recipe, `assets_manifest.json` (sizes, hashes, the source segments each file reads). It checks that the
   player's code rebuilds GD_Wilhelm_UI byte for byte.
3. `python tools/build_release.py [version]`: checks the manifest against the dev-built files, compiles every module,
   refuses game files and any 128+ byte run of TPS content outside the copy operations, then writes
   `release/Enforcer_<version>.zip` (`sdk_mods/Enforcer` + assets, README, MANIFEST.txt).
4. On the player's machine `Mods/Enforcer/assets.py` (run by `setup.py` at import, or `enforcer setup build`) finds TPS
   (Steam / Epic / GOG / `enforcer setup path`), verifies each source segment, builds every missing or stale file into
   `DLC/Wilhelm/Compat` and records it in `DLC/Wilhelm/enforcer_build.json`; `enforcer setup remove` deletes `DLC/Wilhelm`.
   A dev install (`tools/install.py`, no manifest deployed) builds nothing; `Mods/deploy_dev.py --assets` deploys the
   assets too, to try the player flow. The dev tools find the game with `tools/gamepaths.py` (BL2_GAME / TPS_GAME,
   Steam, then `D:\Steam\...`).
