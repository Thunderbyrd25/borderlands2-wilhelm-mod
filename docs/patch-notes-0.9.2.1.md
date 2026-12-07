# Enforcer 0.9.2.1

Update: drop the new sdk_mods folder in over the old one and start the game. Nothing is rebuilt. Wilhelm's head and skin files are the same as in 0.9.2.

## Fixes

- **Crash with "I/O failure operating on 'CD_Wilhelm_...'" (again):** 0.9.2 made sure a damaged head or skin file is never loaded, but the crash could still happen with complete, undamaged files. This time it usually came while a level was loading. The game sometimes loads a head or skin file on its own, by its name. Wilhelm's head and skin files sit in the mod's own DLC folder, and the game only looks up files by name in folders it set up at startup, so it could not find them and stopped with this error. The crash then went off during the next file the mod loaded, so it looked like the mod's own load had failed. Every finished head and skin file of Wilhelm's is now registered with the game by name: whenever Wilhelm is registered (main menu, save load, level start), after every DLC pass, and before each file the mod loads. The game finds the file and loads it normally. Nothing extra is loaded to do this. The 0.9.1 report (Head_Ma_Enf04) was most likely the same problem, not a damaged file.

## For troubleshooting

- Each head or skin file the mod loads is now written to `sdk_mods\enforcer_diag.log` before it is loaded, whatever the "Diagnostic logging" setting. The line says what asked for it (a customization request, or the save being loaded), and it is saved to disk at once, so it is still there if the game crashes.
- When the game loads one of Wilhelm's head or skin files by itself, the log says which one, within a few seconds ("the engine loaded ... by name").
- If registering the files fails, the log says so once ("registering his head / skin files by name failed").
