# Wilhelm for Borderlands 2

Wilhelm (the Enforcer from Borderlands: The Pre-Sequel) as a playable character in Borderlands 2, on the PythonSDK,
built with the research and tools from the Doppelganger (Jack) mod.

Status: host Gaige; gate 1 (his own pawn in BL2) built, awaiting the in-game test. See `docs/wilhelm-port.md`.

## Layout

- `docs/wilhelm-port.md`: what Wilhelm is made of in the Pre-Sequel, what carries over from Jack, decisions, gates.
- `reference/wilhelm-skills.md`: his three trees, tier by tier, with TPS's own text (generated).
- `tools/wilhelm_inventory.py`: inflates his TPS package and BL2's script packages into `work/`, writes
  `work/inventory.txt` (objects, the classes BL2 lacks) and the skills reference.
- `tools/wilhelm_gate.py`: builds gate 1's package (`--install` puts it in `DLC/Wilhelm/Compat/Content`).
- `tools/upktools/`: the Jack mod's package tools, forked.
- `Mods/WilhelmGate/`: the gate's dev mod (`wilgate` console command); `Mods/deploy_dev.py` installs it.
- `work/`: build and recon outputs, not in git.

Nothing from the Pre-Sequel ships: like Jack's, a release will build Wilhelm's files on the player's machine from
their own copy.
