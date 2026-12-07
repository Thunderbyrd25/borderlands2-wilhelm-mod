# Wilhelm in Borderlands 2

Wilhelm (the Pre-Sequel's Enforcer) as a playable class in Borderlands 2, built the way Jack was
(`borderlands2-doppelganger-mod`). TPS runs on BL2's engine, so like Jack's, his meshes, animations and skill data are
copied over rather than converted. The new problems are the parts of his kit that live in TPS-only classes.

**The mod is "Enforcer"** (0.9.0, after the Jack mod's "Doppelganger" and the Nisha mod's "Lawbringer"):
`Mods/Enforcer` in the repo, `sdk_mods/Enforcer` in the game, `settings/Enforcer.json` (an existing
`settings/Wilhelm.json` is copied over on the first load), console `enforcer ...` (`wilhelm ...` still works), log tag
`[Enforcer]`, `sdk_mods/enforcer_diag.log`. The character stays Wilhelm, and so does everything a save or a package
depends on: GD_Wilhelm_* packages, PlayerClassId_Wilhelm, CharClass_Wilhelm, WilhelmCopy_*, DLC/Wilhelm, DLCName
"wilhelm", package id 28 / ExtraPlayerE, the sublibrary block named "Wilhelm", and the tool names below.
Sections dated before 2026-10-12 may still say "Wilhelm" for the mod: the same mod. Commands are written `enforcer ...` throughout.

**Standing rules carried over from the Jack mod:** nothing of TPS ships (the release builds his files on the player's
machine from their own TPS install: Jack's `assets.py` + `delta_make.py`); his files are additions, never edits to a
stock package (the exe hash-checks Startup / WillowGame / Engine); his own DLC folder for audio; his own repo (no
Wilhelm work or tool changes in the Doppelganger repo).

`tools/upktools/` is a fork of the Jack mod's package tools from its working tree at 7bab436 (2026-10-03), with the
two hard-coded Jack paths made relative. `python tools/wilhelm_inventory.py` rebuilds the recon below
(`work/inventory.txt`) and `reference/wilhelm-skills.md`.

## What Wilhelm is in the Pre-Sequel (recon 2026-10-03)

Codename **Enforcer**; content prefix **Cork** (TPS's own codename: `GD_Cork_*`, `Ake_Cork_*`). He is base game, so
everything is under `BorderlandsPreSequel\WillowGame\CookedPCConsole`, not a DLC folder.

| What | Where |
|---|---|
| Body, arms, animations, skills, Wolf, Saint, dialog groups, FX | `GD_Enforcer_Streaming_SF.upk` (3.6 MB; 10.7 MB inflated, 10,300 exports) |
| Heads (19) | `CD_Enforcer_Head_*_SF` x12 base, `DLC\Marigold` x6, `DLC\Petunia` x1 |
| Skins (109) | `CD_Enforcer_Skin_*_SF` x88 base, `DLC\Marigold` x16, `DLC\Crocus` x4, `DLC\Petunia` x1 |
| Class mods (12) | TPS `Startup.upk`: `GD_Cork_ClassMods_SMJ.A_Item_Enforcer.*`, balances `GD_Cork_ItemGrades.ClassMods.BalDef_ClassMod_Enforcer*` |
| Head/skin item balances, presentation | TPS `Startup.upk`: `GD_Enforcer_Items_MainGame.*` |
| Input, class attribute | TPS `Startup.upk`: `GD_Enforcer.InputDevices.*`, `D_Attributes.PlayerClass.PlayerClass_Enforcer` |
| Textures | base `CharTextures.tfc` / `Textures.tfc` (Jack's came from Quince's) |
| Audio | base `Audio\Audio_Banks.pck` / `Audio_Streaming.pck`; banks presumably `GD_Enforcer_Streaming_SF_SFX` / `_Voice` (the rule Jack's audio followed), not yet read |
| Skill text | `WillowGame\Localization\INT\GD_Enforcer_Skills.int` -> `reference/wilhelm-skills.md` |

### His body is a BodyComposition, and the cyborg parts are switches

`BodyClass_Enforcer.BodyComposition` has 56 attachments over the components of `GD_Enforcer_Streaming.Pawn_Enforcer`.
The three "Cyborg Augmentation" skills flip instance-data switches with `Behavior_ChangeInstanceDataSwitch` (their own
BPDs: set on activation, cleared on deactivation), and each switch value shows a different part mesh:

| Switch (attachment) | Set by | 0 shows | 1 shows |
|---|---|---|---|
| `PowerFistActive` (2) | Power Fist | SkeletalMeshComponent_167 + _168 (arm) | _169 (`Skel_EnforcerPowerFist`) |
| `ShockAbsorbersActive` (6) | Shock Absorbers | _170 (`Skel_EnforcerLegs`) | _171 (`Skel_EnforcerPowerLegs`) |
| `VengeanceCannonTrained` (11) | Vengeance Cannon | nothing | _172 (cannon on Spine3) |

Meshes in `Char_Co_Enforcer.Mesh`: `Skel_EnforcerBody`, `_Arm`, `_Legs`, `_PowerFist`, `_PowerLegs`, `_Shoulder`,
`Skel_VengeanceCannon`, first person `Skel_Enforcer_Arms` / `_Arms_PowerFist`. The other switches: the Oz kit's air
mask and boost (`Switch_AirMask*`, `Switch_AirBoost`: no oxygen in BL2, leave at 0), `ColdBreath`, the menu props
(`ViewingStatusMenu`, `IsInMainMenu`), `TerminationProtocolsAura`; plus `IDT_CustomHead` / `IDT_CustomSkin` (Jack's
memory: keep clones on the player's head through `IDT_CustomHead`) and **Saint's follow sockets**
(`SupportDrone_Socket_1..5`, `SupportDrone_EmergencySocket_1..3`).

BL2's script has the same machinery (`BodyClassDefinition.BodyComposition`, `MeshBodyCompositionIndex`,
`Behavior_ChangeInstanceDataSwitch`), so the parts should switch natively once his pawn and body class load. That is
the first thing to prove (gate 1). The robot voice that grows with each augmentation
(`Wilhelm20_VoiceUpgrades`: `OzBehavior_SetPlayerFlag` / `OzBehavior_SetPlayerVoiceFilter`) is TPS-only.

### Wolf and Saint

- **Action skill** `GD_Enforcer_Skills.ActionSkill.ActionSkill_AirPower` is a `PersonalAssistActionSkill`
  (TPS-only). Its native side tracks the two drones (`PersonalAssistant`, `SupportDrone`), the drone health / shield
  shown on the HUD, the target lock (Laser Guided), Omega Strike and Scramble. Its BPD fires two spawner projectiles.
- **Wolf** is an ordinary `WillowAIPawn`: `GD_Cork_PersonalAssistant.Character.Pawn_Cork_PersonalAssistant`
  (mesh `Weap_Co_WilhelmDrone.Mesh.Skel_Wilhelm_CombatDrone`, AI `WillowAIDef_PersonalAssistant`, class
  `CharClass_Cork_PersonalAssistant`, balance `GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant`,
  pools `GD_Cork_PersonalAssistant.ResourcePools.Pool_Health/Shield`, flags `Desummon`, `AlphaStrikeReady`,
  `KamaziActive`, `TeleportHold`, `IntroComplete`). He arrives through `Projectile_WolfSpawner` ->
  `Behavior_SpawnFromPopulationSystem` (a BL2 class). His AI graph has one TPS-only node (`OzBehavior_TeleportDoppel`).
- **Saint** is not a pawn: `GD_SupportDrone.InteractiveObject.IO_SupportDrone` is an `OzSupportDroneDefinition`
  (TPS-only) whose native code flies it between the follow sockets on Wilhelm's body (offset 100-800, max speed
  800, the emergency sockets when he is low, the zoom sockets when he aims). Spawned by `Projectile_SaintSpawner`.
  BL2 has no class that moves like this.

### Classes BL2 does not have (22, `work/inventory.txt`)

| Class | Used by | Likely treatment |
|---|---|---|
| `PersonalAssistActionSkill` | the action skill | a BL2 action skill class + Python (decision 2) |
| `OzSupportDroneDefinition`, `OzShieldStateExpressionEvaluator` | Saint | Saint rebuilt on a BL2 class (decision 3) |
| `OzWillowAnimNode_OptimizeCondition` x6 | `AnimTree_Enforcer`, `AnimTree_EnforcerHands` | retype to a BL2 node; **blocks gate 1**. Jack never hit this (he ran on Gaige's anim tree) |
| `OzInstanceDataExpressionEvaluator` | `WeaponHold1st_Enforcer_Default` | stub; blocks gate 1 if the hold is copied |
| `OzBehavior_ChangeOwnerVisibility` x2, `OzBehavior_BroadcastCustomEventToList` | `PlayerEvents_Enforcer` | `upk_neutralize --retype` to `Behavior_DebugMessage` (Jack's v30 pass) |
| `OzBehavior_ActorList`, `_ArrayAt`, `_Freeze` | action skill BPD, Zero Hour zone, Saint | stubs + Python |
| `OzBehavior_TeleportDoppel` | Wolf's AI | stub (leash him from Python as Jack's clones are) |
| `OzBehavior_ForceSpreadStatusEffect`, `_GetRandomEnemyInRange` x3 | Hazmat Containment System | stubs + Python |
| `OzBehavior_SetPlayerFlag` x6, `_HasPlayerFlag` x3, `_SetPlayerVoiceFilter` x4, `OzPlayerFlagDefinition` x3 | voice upgrades | drop, or a Wwise state later |
| `OzVengeanceCannonWeaponTypeDefinition`, `Behavior_SpawnWeaponAndEquip`, `_ClearWeaponSlot`, `_UnequipWeaponSlot` | Vengeance Cannon | the cannon's weapon type + slot handling are TPS-only: Python, or a projectile fired from the shoulder socket |
| `Behavior_Trace` | Saint's Zero Hour anim | stub |

### Skills (`reference/wilhelm-skills.md`)

Three trees: Hunter-Killer (Wolf), Cyber Commando (Wilhelm, augmentations), Dreadnought (Saint, survival); 35 skills.
Most are data BL2 runs natively once relinked (attribute effects, kill skills, damage events), as Jack's were. The ones
that lean on TPS systems:
- **Meteor Slam**: the Oz kit slam (Jack's Laser Surplus had the same problem; it was retargeted).
- **Cold War**: Freeze / cryo, which BL2 does not have.
- **Laser Focus**: TPS laser guns (the separate lasers mod, paused).
- **Termination Protocols**: TPS's replacement for Fight For Your Life.
- **Shock Absorbers**: fire while sprinting (`WillowPlayerPawn.AbleToFireWhileSprintingSkill`, TPS-only).
- **Hazmat Containment System**: the Oz behaviours above.
- **Vengeance Cannon**: the cannon's weapon type above.

## What carries over from Jack

Paths are in `borderlands2-doppelganger-mod/Mods/Doppelganger` unless noted; the "why" is in its `docs/DEVLOG.md` and
the auto-memory notes.

| Need | Jack's solution | For Wilhelm |
|---|---|---|
| 7th roster slot, save chain | `characterslot.py` (runtime PackageDef / CharacterDef / class id / name id / PlayerClassDefinition / profile from Gaige's templates, re-registered before each roster read) | same route; **PackageId 28** (Jack 26, Zane 27; never changes once a save exists); `CharacterName = "Wilhelm"` is also his gate (Jack's mod gates on `"Jack"`, so the two coexist on one host) |
| Copying TPS objects into a BL2 package | `upk_copy_exports.py` + `upk_verify_copy.py` / `object_arrays.json`, then the post-copy fixes: FName numbers, BPD native tails, AimOffset names, component headers, ClassPackage imports, duplicate exports / TFC offsets, shadow copies | same tools (forked); every one of those fixes cost Jack a crash, so run the whole list after every copy |
| TPS skill trees | v30 import pass: copy groups, `upk_fix_bpd_tails`, `upk_neutralize --retype`, `upk_relink_from_source`, branch hookup (DEVLOG "Skill trees and skills") | same, on `GD_Enforcer_Skills.*`; Layout objects come with the branches (copied whole, never edited) |
| Skill icons | SwfMovie + frame-label pairs (`upk_assign_skill_icons.py`) | `SharedSkillIcons_Wilhelm.SkillIcon-Wilhelm` is in his package; BL2 has no `SkillIconTextureName` |
| TPS-native skill events | `skills.py`: `FireCustomEvent` for Oz* events, designer attributes written from Python | same pattern for the Wolf / Saint events |
| Two pets on one action skill | `digijack.py`: native Deathtrap slot + a Python-spawned second pawn; spawn limits, `PlayerMasterPRI` / KilledBy, collision, retirement rules (never interrupt AttackLoop, no Destroy), level change at PreCommitMapChange | Wolf = the native slot, Saint = the second (decision 3) |
| Pet combat parity | TPS AI chain ported (`GD_Quince_JackClone`), homing parity, two-game AI parity check | Wolf's AI (`WillowAIDef_PersonalAssistant`, `GD_ProbeShared` stances) the same way |
| Heads and skins | `customs.py` / `build_customs.py`: CD packages from Gaige's `CD_Mechro_*` templates, keyed drop pools, SKU 0 asset libraries, defaults unlocked | **usage `CustomizationUsage_ExtraPlayerE`** (Gaige A, Krieg B, Jack C, Zane D); **profile indices 1100-1227** (Jack 900-1028; 128 items) |
| Class mods | `classmods.py`: definitions relinked to the runtime class id, per-class COM pools, BL2 COM master material, SKU 0 asset libraries, presentation lists, `bRunEffectsAsSkill` | his 12 from TPS `Startup.upk` |
| Audio / dialog | own DLC folder (`dlcbundle.py`, `install_dlc.py`), banks named after the streaming package, `RequiredBank` safety net, `story_audio.py` / `storylines.py` | his banks out of TPS's base `Audio_Banks.pck`; dialog group `GD_Cork_Dialog_Player.VOBD_Player_Enforcer` |
| No redistribution | `assets.py` (finds TPS on Steam / Epic / GOG, rebuilds, hash-checks) + `delta_make.py` | same, with base-game sources instead of Quince |
| Streaming package kept alive | `rooting.py` (RF_RootSet ObjectReferencer) | same |
| Co-op | GUID stamp, net index fix, package map (`upk_stamp_package_guids.py`, `upk_fix_net_indices.py`) | same |
| Crash triage | `devtools/mdmp.py`, `doppel_fault.log`, `unrealsdk.calls.tsv` for hangs | same |
| Action-skill HUD bar | `ActionSkillTime` is a 0..1 fraction | same |

Sources are the TPS / BL2 files and this research only (user, 2026-10-03: not Project Moonshot).

## Decisions

1. **Own repo** (done): `borderlands2-wilhelm-mod`.
2. **Host class: Gaige** (decided 2026-10-03), as Jack. Every piece of Jack's class code is written against her
   templates (`CharClass_Mechromancer`, `Profile_Mechromancer`, the `CD_Mechro_*` defaults, the level 30 boost), and
   `DeathtrapActionSkill` gives one native, throw-free pet slot plus a native `MedicBeam` (a candidate for Saint's
   heal). Two Gaige-based characters coexist because each mod gates on its own `CharacterName`. Cost: needs the
   Mechromancer DLC, as Jack does. The alternative is Axton (base game; `ScorpioActionSkill` has two native slots),
   which Jack left after the throw-deploy and the custom-spawn resource-pool corruption (DEVLOG "Action skill
   research").
3. **Drones** (decided 2026-10-03): Wolf on his real TPS AI in the native pet slot (Jack's parity approach), Saint as the
   Python-spawned second pawn on a hover / follow AI that keeps to Wilhelm's follow sockets. Python cannot move him
   frame by frame (`SetLocation` and the other native-index functions are dropped when called from Python), so his
   following has to come from AI or attachment.

## Gates (riskiest first)

User's decisions, 2026-10-03: host **Gaige**; drones as recommended (Wolf on his TPS AI in the native slot, Saint
the Python-spawned second pawn).

1. **His pawn runs in BL2** (PASSED 2026-10-03: body, head, animations, the three augmentation switches; see below).
2. **Wolf** spawns in the native slot, follows, fights on his TPS AI, decays and retires cleanly.
3. **Saint** follows and heals.
4. Roster slot, save chain, heads/skins (built 2026-10-03, below), then skills, class mods, audio and dialog,
   delta build and release, co-op.

## Gate 1: his own pawn in BL2 (PASSED 2026-10-03)

`python tools/wilhelm_gate.py [--install]` writes `work/gate/GD_WilhelmGate_SF.upk` (32.8 MB) and installs it in
`<BL2>/DLC/Wilhelm/Compat/Content`; `python Mods/deploy_dev.py` installed the `WilhelmGate` dev mod (retired since: its package is gone).

**The package** is Gaige's stock `GD_Tulip_Mechro_Streaming_SF` (sha1-checked against the Jack manifest's source
hash) with 680 exports of Wilhelm's copied in from `GD_Enforcer_Streaming_SF` (pawn and its 49 components, body
class, both anim trees, weapon holds and their special moves, death, melee, `Char_Co_Enforcer` meshes / materials /
textures / physics, `Anim_Co_Enforcer`, `Anim_Co_1st_Person`, `Anim_Co_VengeanceCannon`) and his default head
(`Skel_Enf000` + `Mati_Enforcer_Head` + textures) from `CD_Enforcer_Head_Default_SF`. What it does, in order:
- References to shared content resolve by path to BL2's copies in Gaige's package: his body and head MICs are
  instances of BL2's `Common_Materials.Player.Master_Player`. Everything outside the copy set is None: skills,
  `PlayerEvents_Enforcer` (the Oz kit's air mask), FX, sounds, dialog, the drones' menu props, the moon items.
- `upk_fix_skelmesh_copy` on all 11 skeletal meshes (the fork now also takes an imported material:
  `CubeForCode` uses `WillowEngineMaterials.Mati_DefaultMaterial`).
- `upk_fix_aimoffset_names`: 27 bone names + anim names in the AimOffset profile remapped (incl. `Bone_PowerFist`).
- `upk_fix_bpd_tails`: nothing to do (the 25 copied providers have no variable records).
- `Pawn_Enforcer.LinkedOnDemandPackage` -> Gaige's `MechromancerMarker` (his own marker would name a package BL2
  cannot load).
- The six `OzWillowAnimNode_OptimizeCondition` nodes -> `Engine.AnimNodeBlend` (their parent class), Oz-only tags
  dropped, fixed on one child: IsUsingVehicle -> FALSE, UseDefaultGravity -> TRUE (both trees; the hands' node was
  cooked on FALSE), FiringMainWeaponAndSprinting -> FALSE. The unused class import is overwritten with a copy of
  the AnimNodeBlend import. `OzInstanceDataExpressionEvaluator_1` is not copied (melee option 2's condition; option
  1 has none, so it was never reached first).
- `AttributeStartingValues` (TPS-only attributes), `DialogGroups`, `BreathingLoops` emptied instead of holding None.
- TPS's `Anim_Soldier.Soldier_1st` (3 sequences of Axton's FP set his arms use) copied as
  `Anim_EnforcerSoldier.Soldier_1st`, so it never stands in for Axton's own set.
- Five textures inlined byte-exact from TPS's `CharTextures.tfc` (`upk_reinline_from_tps`).
- Three MICs get Gaige's `Mati_MechromancerBody` tail (BL2-compiled permutation), its texture list pointed at
  Wilhelm's body / head textures (her three only; the donor also lists engine textures that stay).
- Audits (`work/gate/audit.txt`): 0 suspect imports, 0 out-of-range names, every copied export's tagged block
  parses; the only wrong references are the two intended (marker, renamed anim set). `PhysicsAssetInstance.Constraints`
  needed adding to the copier's object arrays (its catalogue calls the name "mixed": floats elsewhere). Offline render
  of every part from the built file in bind pose: `work/gate/wilhelm_parts.png`.

**The dev mod** (`Mods/WilhelmGate`): `wilgate on` loads the package by path, roots the archetype, body class and head
parts (RF_RootSet, checked against the Transient package), and arms a PRE hook on
`WillowGameInfo.SpawnDefaultPawnFor` that points `pc.PlayerClass.PawnArchetypePath` at `Pawn_Enforcer` for that one
call (the POST hook puts it back, so the menu stand-in and the save never see it). A 0.5 s watch puts his head back
and clears skin overrides on his parts when BL2's customization system re-applies the character's own.
`wilgate fist | legs | cannon [0|1]` calls `ChangeInstanceDataSwitch` (native, callable from Python; what the skills'
`Behavior_ChangeInstanceDataSwitch` calls on an authority pawn).

### Test

1. Start the game with the `wilhelm` mod profile (`Documents/bl2-mod-profiles`, `BL2 - wilhelm.bat`: WilhelmGate on,
   none of our other mods, Gaige's `Save987F.sav` active). The save must be **Gaige's**: the package is a copy of hers
   and her own package loads first, so its copies of her objects stay unused. Console: `wilgate on`, then Save &
   Quit and Continue.
2. Expected: you spawn as Wilhelm. `wilgate view` for third person: his body, head and legs, moving with his own
   animations; first person shows his arms. Skin: his default (the watch clears Gaige's skin off his parts).
3. `wilgate fist`, `wilgate legs`, `wilgate cannon`: the Power Fist arm, the Power Legs, the shoulder cannon appear
   (again to swap back).
4. `wilgate status` / `wilgate parts` log what the pawn holds; `[WilhelmGate]` lines in the log say how the spawn went.
5. `wilgate off`, Save & Quit, Continue: Gaige again. Restart the game before playing anyone else normally.

Not in the gate: sounds (footsteps, melee), particles, his skills; Gaige's action skill still runs on her definitions.

### First run (2026-10-03)

- **The spawn works.** On a Gaige save, `wilgate on` + Save & Quit + Continue spawned
  `WillowPlayerPawn_1` from `GD_Enforcer_Streaming.Pawn_Enforcer` (FindAlreadyLoadedObject found it after the
  by-path load). His body, his head and his animations drew in third person. The watch replaced Gaige's head
  (`CD_Heads_Mechro_Orchid.Skel_Mechro042`) and cleared the customization system's runtime skin instances off his
  parts three times in the first second, then the game stopped re-applying them.
- **His legs and the arm part drew bright green** (his default colours are dark grey / brown / orange; the torso and
  head looked right). Open: the probe below logs what each part draws.
- **`wilgate fist` crashed in BL2's own code**: "Assertion failed: i>=0 && (i<ArrayNum||(i==0 && ArrayNum==0))
  [Array.h line 605]". From the dump (EBP chain, then the disassembly): WillowPawn's native ChangeInstanceDataSwitch
  (`Borderlands2.exe+0xd486a0`) -> the switch helper (+0x8f83f0) with the pawn's InstanceDataState (pawn+0xbb8),
  ReplicatedInstanceDataState (pawn+0xbc4) and the BodyComposition.Attachments of the object whose pointer is at
  pawn+0x92c -> +0x8ee2a0, which builds one 20-byte record per attachment of that object (marking the first 32 from
  the removed-parts bitfield) and then indexes them by `BodyCompositionIndex - 1` of every live instance-data entry.
  An entry past that object's attachment count is the assertion. TPS's script overrides ChangeInstanceDataSwitch on
  WillowPlayerPawn (and has ChangeSavedInstanceDataSwitch); BL2's player pawn falls back to WillowPawn's. Neither body
  class sets ExpectedInstanceDataSize or MaxExpectedComponents; Gaige's composition has 15 attachments and one switch
  (ViewingStatusMenu), Wilhelm's 56 and twelve.
- Dev mod 0.0.2: `wilgate probe` (read-only) names the property at pawn+0x92c, the object and its attachment count,
  lists every live entry (flagging indices past it) and what every part draws; the switch commands refuse with the
  reason instead of crashing. The `wilhelm` profile now also parks OzGate, Cryo and ClaptasticVoyage (OzGate was on
  during the first run).
- **Second run: opening the inventory crashed the same way** (same assertion, same native chain +0xd486a0 ->
  +0x8f83f0 -> +0x8ee2a0, reached from script through the SDK's hooks): the status menu flips ViewingStatusMenu on the
  player pawn. So every switch flip on his pawn asserts, not just the augmentation ones, and the probe never ran.
  Dev mod 0.0.3: a PRE hook on `WillowPawn:ChangeInstanceDataSwitch` blocks a flip on his pawn whenever the native
  code would assert (any other pawn untouched), and the probe runs by itself 3 s after his spawn. The profile also
  parks AureliaGate.
- **Third run: no crash (inventory and `wilgate fist` blocked), and the probe found the cause.** The pawn spawned
  from his archetype, but `pawn.BodyClass` was Gaige's `BodyClass_Mechromancer` (15 attachments; the object at
  pawn+0x92c IS `WillowPawn.BodyClass`). `WillowPlayerController.ApplyCharacterClassDefaults` runs after the spawn
  and sets the pawn's BodyClass from `FindAlreadyLoadedObject(PlayerClass.PawnArchetypePath).BodyClass`, and the gate
  had already put Gaige's path back. Her composition went on over his: `pawn.Mesh` drew `Skel_MechromancerBody` with
  her pirate skin (what looked like Gaige in the screenshots), his arm / shoulder / legs / FP arms stayed attached,
  and the live instance data mixed both tables (35 entries, his indices up to 56 against her 15). The giant leg in
  the status menu is his part drawn on her menu body.
- The green parts draw `Mati_Enforcer_Body` (probe) and show his textures properly in the menu. Not explained yet:
  Master_Player's `p_EmissiveColor` default is that green (both games; TPS's Master_Player is a separate compile, Id
  c852e8da vs BL2's 2a86b6eb), but his mask's emissive channel (left half B) is black in BL2's layout, which his mask
  otherwise follows (`work/gate/wilhelm_mask.png`). His head (no mask) was not green.
- Dev mod 0.0.4: ApplyCharacterClassDefaults also sees his archetype path (PRE / POST, like the spawn), so his
  BodyClass stays his; `wilgate mat own | gaige | noemissive | nomask` for the green.
- **Fourth run: gate 1 passes** (user: "looks good"). BodyClass stays `BodyClass_Enforcer` (the probe: 56
  attachments, switches safe); his own body, head and animations; `wilgate fist / legs / cannon` each flip their
  switch and BL2 creates the part (`Skel_EnforcerPowerFist`, `Skel_EnforcerPowerLegs`, the cannon) natively.
  BodyComposition switches work in BL2 once the body class is right. Not green any more: the green came from the
  mixed body (his parts under her composition). His MIC's parameter ExpressionGUIDs are BL2's own (TPS's
  Master_Player has the same expression GUIDs, only the compile Id differs).
- `wilgate mat`: runtime children of his MIC (noemissive / nomask) draw grey and untextured (a plain child of a
  static-permutation instance takes the base defaults; not his MIC's problem); Gaige's MIC draws her texture on his
  UVs, as expected.
- **Open: entering the inventory put Gaige's head back** (the status menu re-applies the saved head; the tick watch
  does not run while the menu is up). 0.0.5 dresses right after `WillowPlayerPawn.SetViewingThirdPersonMenu` and
  `WillowPlayerPawn.CustomizationApplied` (POST). The real fix is his own head customization (the class step, as
  Zane's 2b).

## His own class and all his cosmetics (PASSED 2026-10-03)

User, 2026-10-03: "lets get his model and everything sorted before we move on to gate 2", scope **own class + all
cosmetics**. Replaces the gate's spawn swap and dress watch: the game itself now spawns, dresses and saves him.

**The class** (`Mods/Enforcer`, `character.py`): the Zane mod's roster route ported to Gaige. Runtime objects in
`GD_Wilhelm_Package`: PackageDef id **28** (never changes once saves exist), DLC character def, class id (from
Gaige's, class name Enforcer), name id "Wilhelm" (from Gaige's: her portrait and icons are placeholders),
`CharClass_Wilhelm` (from `CharClass_Mechromancer`, `PawnArchetypePath = GD_Enforcer_Streaming.Pawn_Enforcer`, which
`SpawnDefaultPawnFor` and `ApplyCharacterClassDefaults` both read), new-character save `Profile_Wilhelm`. Licensing hooks
say yes for his objects only; a Wilhelm save's load result 4 is turned into 1 (the Jack mod's FinishSaveGameLoad fix).

**The main package** (`tools/wilhelm_package.py` -> `GD_Wilhelm_SF.upk`, 34.3 MB, loaded by path at the first frame and
rooted): the gate build plus his TPS on-demand marker, `WilhelmHead_MASK`, and his default head and skin
(`GD_DefaultCustoms_Wilhelm.Wilhelm.Head_Default` "Wilhelm" / `.Skin_Default` "Wilhelm's Battle Gear", usage
`CustomizationUsage_ExtraPlayerE`). Every namespace inherited from Gaige's file is moved under `WilhelmCopy_` so
nothing of ours sits at her paths (the Jack mod's black body and silent Gaige); the file's own package export is
`GD_Wilhelm_SF` (it was Gaige's file name: a package of her file's name in memory before her file loads).

**The cosmetics** (`tools/wilhelm_customs.py`: `table`, `heads`, `skins`, `defs`, `check`, or `all`):
- `tools/customs_table.json`: all 126 non-default ones (18 heads, 108 skins: base game, Marigold, Petunia, Crocus), TPS
  display names, profile indices **1100-1225** (kept once given; the registry range is 1100-1227).
- One `CD_Wilhelm_<Head|Skin>_<X>_SF.upk` each on Gaige's same-named CD template (BlueA when she has none): TPS's
  mesh / instances / textures copied in, every texture of his inlined from TPS's caches (a streamed texture in a package
  loaded by path from DLC/Wilhelm cannot reach any .tfc), each instance's TPS tail replaced by the Gaige template's
  BL2-compiled one with his textures in its list. Skins import his six base textures from `GD_Wilhelm_SF` (a DLC
  skin's own copy counts as base when its top mip is byte-identical); decals are TPS's own, inlined (Gaige's copies
  stream from her cache); patterns, two logos and a stub are imports of BL2's identical objects. TPS's
  `Common_GunMaterials.Logos.FacePaint_SirenBanditEpic` (BanditA) is copied as `Enforcer_Common_GunMaterials...`:
  BL2 has the package as an import, so the copier would drop that outer.
- `GD_Wilhelm_Customs.upk`: the 126 definitions, 105 unlock items + balances, one pool per BL2 reward pool
  (`GD_CustomItemPools_Wilhelm.Wilhelm.<BL2 pool leaf>`), from Gaige's Tulip_Startup templates.
- `check`: tag chains, tail texture lists, every texture his materials draw is inline or an allowed import, no
  definition outside `GD_AllCustoms_Wilhelm`, no Gaige namespace at her paths, the file's own-name export.

**Unlocks** (`Mods/Enforcer/customs_unlocks.json`, `customs.py`): TPS gives Wilhelm and Jack the same reward key per
cosmetic (`work/tps_customization_keys.json`, 104 keys, every one has both), so each of his takes the BL2 source the
user approved for Jack's counterpart (the Jack mod's `build_customs.UNLOCKS`): 105 drop from BL2's reward pools (e.g.
Space Pirate from Head7, Guardian Tusks from Lobelia's head pool), 5 of those also from the slot machines (CyanB,
GreenC, PinkB, DahlB, MaliwanB), 21 start unlocked (Beany Badass, Star Hawk, Gearbox, the F/G/H colours). At
registration and every 5 s: his class id's `CharacterCustomizations` bound key -> his pool (every unclaimed key gets
his Head1 / Gray pool, never another character's), his items joined to the SKU 0 asset libraries
(`PackageAssetSublibrary_WilhelmCustoms*`), the slot machine patched in his sessions, the starting ones unlocked.
`enforcer unlocks` reports it; `enforcer give Skin_BlueA` / `enforcer give pool:Head2` drop one.

Not done here: roster art (Gaige's portrait / icons), class mods, his own skills, drones, audio.

### Test

1. `python tools/install.py` (refuses while BL2 runs), then `BL2 - wilhelm.bat` (Wilhelm on, WilhelmGate and the
   rest parked).
2. Character select: Wilhelm (Enforcer) is on the roster; the preview wears his head and battle gear. New game as
   Wilhelm.
3. In game: his body and head; inventory and status menu keep his head (and do not crash); `enforcer fist` etc. still
   flip parts.
4. Quick Change: his heads and skins list (the 21 starting ones unlocked), each previews and applies.
5. `enforcer give Skin_BanditA`, pick it up, use it: unlocked. `enforcer unlocks` all true.
6. Save & Quit, Continue: still Wilhelm, still dressed as chosen.

### First run (2026-10-03)

- **Roster and save chain work.** Wilhelm (Enforcer) is on the class select. A new character spawned from his archetype
  and the engine applied his own head and skin (`CD_Wilhelm_*_Default.Default`, log "the engine applied his own").
  The class select previewed his skins and heads, loading each package by path in 4-14 ms. Unlocks: 97 reward keys
  bound plus 6 unclaimed covered; libraries joined at ItemTypes #103 / Balance #141; 21 starting ones unlocked.
- **His body drew flat green, head fine** (screenshot at the class select). Cause: his three body textures
  (`WilhelmBody_DIFF/NORM/MASK`, a 4096x2048 atlas) are `LODGroup = TEXTUREGROUP_WorldAtlas`, a group TPS added to
  its Engine. BL2's TextureGroup enum lacks it, so it loads as an invalid byte and the texture sits at a tiny mip. The
  mask's averaged emissive channel times Master_Player's default green emissive gives the glow. His head textures
  are in the Character groups. Not the CustomSkinType tag (Jack's working skins carry CUSTSKIN_Body too) and not the
  tail donor (the head has the same one). Fix: `tools/enum_audit.py` finds every byte-enum value BL2's script lacks;
  both builders now map them (atlas -> Character / CharacterNormalMap / CharacterSpecular by role; the TPS artifact
  gear likeness -> `LOOKLIKE_OffhandWeapon`, always empty, so hidden) and fail `check` on anything left. Also hit:
  the EnfPet skin's own three textures. `WillowAnimNode_WeaponRecoil.WeaponSlot` is not a BL2 property, so it is skipped.
- **His icon was Gaige's.** `tools/wilhelm_ui.py` -> `GD_Wilhelm_UI.upk` (package `UI_Wilhelm`), the Zane mod's
  route: Gaige's three icon movies with their image renamed, TPS's own images (`UI_CharacterIcons.WilhelmIcon_I1`,
  `UI_HUD_CharacterIcons.Coop-wilhelm-icon`, `UI_CharacterPortraits.Wilhelm_I1`) cropped to their opaque part and
  fitted to her image sizes. The co-op icon is turned from TPS's teal to her green. `character._apply_art` sets them
  on his name id at the first roster read. The action-skill HUD icon stays Gaige's while he plays Deathtrap.
- **"Only 3" in the head list** = his three starting heads (Wilhelm, Beany Badass, Star Hawk). The other 15 drop from
  BL2's reward pools. Added Jack's "Unlock all cosmetics" mod setting (off by default), plus `enforcer unlockall` /
  `enforcer lockall` (profile-wide).
- Quiet: the unlock tick no longer logs "no class id yet" every 5 s before the roster registers him.

### His height in the menus (2026-10-03)

User: "it's hard for me to preview him because he's so incredibly tall, how does tps handle his quick change and
inventory height?" Measured: TPS scales his pawn by 1.08 (`DrawScale3D`); head top 117 uu above the pawn's centre
against Gaige's 83, about 203 uu standing against her 165. Our pawn matches TPS exactly. What TPS does:
- **Quick Change: a camera of his own.** TPS's machine (`GD_GameSystemMachines.InteractiveObjects.
  CharacterCustomizationMachine`) has three `Behavior_GFxMoviePlay`s by class: `UI_Customization.Customization_
  Definition`, `_Claptrap`, `_Wilhelm`. His raises the default's cameras with the same distances: head tab (framed on
  the Head bone) z 65 -> 82, body tab 20 -> 30, the other two 40 -> 50. BL2's machine plays only the default
  (map-cooked: Sanctuary_P, SouthernShelf_Dynamic...).
- **Inventory: nothing.** `UI_StatusMenu.StatusMenu_Definition` is the same in both games, camera (-185, -66, 40). TPS's
  only other one is Claptrap's (pulled back to (-210, -100, 40), picked through `GD_HUD.HUDDefinition`).
- **Class select: nothing per class.** `CharacterSelectUIPrimaryStandInOffset` is (-2.95, 1.4, -3.51) on every TPS
  class. His `BodyClass_Enforcer.PrimaryStandInOffset` = (0, 0, -8) lowers his stand-in, and we keep it.

`Mods/Enforcer/menucam.py`: while the local player is Wilhelm, BL2's Quick Change definition gets TPS's Wilhelm heights
and the inventory's tab cameras get the same +10 as his Quick Change body tabs (ours, not TPS's). Anyone else gets
BL2's back (shared objects). Run from the 1 s PlayerTick, which runs while walking up to a machine. `enforcer menucam`
reports the heights.

**Second run (2026-10-03): passed** (user: "done, looks great"). Textured body, his own icons and portrait, all
126 unlocked through the setting, Quick Change and inventory framed for his height (log: cameras 82/30/50/50 and
50 x 8), the engine applied his head and skin, no errors in the log. Next: gate 2 (Wolf).

## Gate 2: Wolf in the native pet slot (started 2026-10-03)

**Recon.** Gaige's action skill spawns her pet with one reference: `ActionSkill_DeathTrap.BehaviorProviderDefinition_15.
Behavior_SpawnFromPopulationSystem_8.PopulationFactoryBalancedAIPawn_0.PawnBalanceDefinition` =
`GD_Tulip_Balance_SkillActors.DeathTrap.Pawn_Balance_DeathTrap`, the pawn saved in the skill's `DeathTrap` slot. The
Jack mod repointed the same reference in its copy of the graph. Her skill package loads on demand when his class's
`SkillTreePath` (copied from hers: `GD_Tulip_Mechro_Streaming.SkillTree.SkillTree_Mechromancer`) is resolved.

Wolf in TPS (`GD_Enforcer_Streaming_SF`): `GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant` ->
`GD_Cork_PersonalAssistant.Character.Pawn_Cork_PersonalAssistant` (WillowAIPawn; mesh
`Weap_Co_WilhelmDrone.Mesh.Skel_Wilhelm_CombatDrone`, anim tree `GD_Cork_PersonalAssistant.Anims.AnimTree_PersonalAssistant`,
set `Anim_Co_WilhelmDrone.Anim_Wilhelm_Drone`) -> `CharClass_Cork_PersonalAssistant` (`PHYS_Flying`, air speed 800,
health x5, non-weapon damage x2, an enemy shield skill, AI `WillowAIDef_PersonalAssistant`); body
`BodyClass_Cork_PersonalAssistant` on TPS's probe enemies' shared body (`GD_ProbeShared`). 258 objects in his own
groups; one TPS-only class among them (`OzBehavior_TeleportDoppel`, his leash). His AI's skill checks (Afterburner,
Kill Switch, Rolling Thunder...) reach Wilhelm's whole kit; a closure from there is the whole package.

**Gate 2a build** (`tools/wilhelm_gate.py`, then `tools/wilhelm_package.py`): his groups, the drone meshes / anims /
textures, `GD_ProbeShared`, his rockets (`AirPower_Projectile`, `_Corrosive`, `Projectile_OmegaStrike` + child) and
the Loader RPG explosion they deal damage with, plus the small shared definitions his AI reads (AI flags, root
motion, shield / health inits; BL2 cooks those into maps, so they are copied and then moved under `WilhelmCopy_`).
Left out (None): his skill checks, dialog, sounds, every particle effect, the rockets' mesh. So the rockets fly
unseen for now. The drones' own materials are instances of TPS's `Master_CreatureEthereal` (no BL2 master, no BL2
shaders), so the meshes draw their `_Menu` instances of BL2's `Master_Player` (grafted tail, his textures). The
teleport node is copied, emptied and re-classed to `Behavior_DebugMessage`.

**Runtime** (`Mods/Enforcer/wolf.py`): while the local player is Wilhelm, Gaige's factory spawns Wolf's balance
(restored for anyone else: one shared object, so co-op with a Gaige is this gate's known limit). Every Wolf is
logged when he appears and 5 s later (AI class, physics, health / shield, distance and height to Wilhelm, speed,
controller, target, PlayerMaster). `enforcer wolf` reports on demand.

Build fixes on the way (each one a None that native code would walk): his AI's priority node had a skill evaluator
child (Rolling Thunder's: the 4-object skill is copied, never active); his class's third starting attribute (the
enemy shield multiplier, copied); the balance's item pool list, his dialog group and pain lines (emptied); the probe
shield hit region's three Loader behaviours, his digistruct effect and four sound posts (emptied and re-classed, with
the teleport node and TPS's `WA_CS_Wilhelm` achievement node, which BL2's enum lacks: loaded as garbage it could
unlock a BL2 Steam achievement). `BTIMER_2` was an enum_audit false positive (FName number), fixed.

### Test (gate 2a)

1. `BL2 - wilhelm.bat`, load your Wilhelm. Console: `enforcer level 5`, then spend the skill point on the action
   skill (Gaige's tree for now).
2. Use the action skill: Wolf (the drone) should appear where Deathtrap would, fly, follow and attack. No jets,
   rocket trails, sounds or dialog yet, and the rockets are invisible. Damage on enemies is the sign he fights.
3. `enforcer wolf` while he is out; the log also records him on arrival and 5 s later.
4. Let the skill run out; Wolf should go away. Then play on for a minute (map change too, if you can).

### Runs (2026-10-03/04)

1. **Cast crashed**: BL2's assertion `Array.h` 605 on Southern Shelf, from a native tick chain (EBP walk: +0x2adecd
   -> +0xd92eb7 -> +0x9d4985 -> +0x9c6a6a -> +0x9b43aa -> +0x9b520f -> +0x9b4fb4), not gate 1's switch path.
2. **No Wolf, no crash**: "Pawn_Balance_PersonalAssistant not resident". GD_Wilhelm_SF was never rooted (package.py
   roots only Wilhelm's ten objects), so the map-load garbage collection freed Wolf's whole chain and the factory
   kept Deathtrap. `enforcer wolf off` showed Gaige's skill casts fine on Wilhelm's body (her summon animation and
   beam are not a problem). Fix: `Mods/Enforcer/rooting.py`, the Jack mod's ObjectReferencer route: every object of
   his namespaces (1133, read from the file's export table) held by an RF_RootSet referencer in Transient, built
   at package load, probed every 5 s (reload + re-root if Wolf's balance ever goes).
3. **Wolf spawned, then the same assertion**: the call trace (`enforcer trace`) shows the spawn complete (balance,
   possession, behaviour providers, his afterburner switches), then his AI ticking. Cause: his AI tree's
   `NodeList[n].Children` are INT node indices (`[1, 2, 14]`, `[3, 4, 8, 9]`, `[5, 6, 7]`, `[10, 11, 12, 13]`), and
   the copier's hard-coded object-array list has `Children`, so it rewrote them as export numbers (6573 ...) and BL2's
   AI indexed a 15-node tree at 6573. (The "None child" fixed earlier was this misreading; the Rolling Thunder copy
   it prompted is gone.) Fix: the fork's copier leaves `Children` inside `.NodeList[` as ints (`INT_ARRAYS_IN`);
   the gate build now fails on any array whose source values are all small ints but changed in the copy
   (`int_array_audit`: 0 after the fix; the four lists match TPS).

4. **Wolf works: flies, follows, circles enemies, no damage.** His fire chain (AI graph): attack event -> 1 s ->
   `Behavior_Metronome_49` (5 ticks, `TickInterval` from a variable) -> `Conditional_304` (not desummoning) ->
   normal or corrosive bolt (`Att_VenomBolts_*` roll) -> `Behavior_AIThrowProjectileAtTarget_48` from `FX_Eye` ->
   `AirPower_Projectile`, whose graph deals 57 damage in 256 u. The interval variable is the designer attribute
   `GD_Enforcer_Skills.Misc.Att_CombatDrone_FireDelay` (base 1.25 s), and it and the venom / Fire Support / Rolling
   Thunder attributes had been left out (None in the graphs' variable records). Now copied (plain BL2 classes); the
   tail fix reports no None variables.

5. **Still 0 damage** (hit log on `Pawn:TakeDamage`: 40 hits, all 0.0; his own health 0 / 0). Cause: the main build's
   WilhelmCopy_ rename moved 283 IMPORTS too. Seekfree files hang their references to BL2 objects (D_Attributes,
   GD_Balance_HealthAndDamage inits, impacts, dialog events, the Second Wind anim) under export package stubs, so
   renaming a stub renamed the imports to paths nothing has (None in game). His rocket damage init
   `Init_ProjectileDamage` was one; so were his health pool attributes, and several of Wilhelm's own since the class
   step. Fix: `upk_detach_imports.py` re-parents those imports onto import packages before any rename (both builders);
   their checks fail on any import under a renamed path.
6. **Gate 2a PASSED (2026-10-04)** (user: "he takes damage, deals damage, rockets just invisible"). 22.1 per rocket at
   level 5 (a Marauder Grunt, 77 HP, in four hits), Wolf 512 HP and taking damage. Next: gate 2b (visuals first).

Gate 2b (after 2a flies and fights): his ethereal material, jets and contrails, rocket visuals, digistruct in / out,
sounds and dialog, the leash and decay (TPS's numbers, Jack's retirement rules), PlayerMaster for damage numbers if
the native slot does not set it.

### Gate 2b, rockets (2026-10-04)

TPS's `AirPower_Projectile` is a Loader RPG with its own trail: `Part_Airpower_Projectile` (GD_Enforcer_Skills) plus
the Loader's `Part_XPLoader_PowerCore_Glint` on the rocket and `Part_EXPLoader_Plasma_Impact` from its behaviour graph
(Venom Bolts: `Part_VenomBolt` / `_Impact`). The Loader is a BL2 enemy, so all of it but the three Enforcer systems
is BL2 content: `tools/wilhelm_fx.py` walks the closure (tags plus the material tails' texture lists) and takes
**BL2's own copies** from `Boss_Cliffs_CombatLoader` (Grass_P for `DirtSpecs_Dif`). Only the three Enforcer systems
come from TPS. Why BL2's copies: TPS's `Mati_Dirtkick2` and `Math_Based_Spark_Glint_Inst` carry static-permutation
keys BL2's RefShaderCache lacks, even ignoring bOverride (they would draw the default material). Every other
material's id is a RefShaderCache key. References BL2 loads at startup (Startup, WillowGame: `Mat_Lightning_Vertical`,
the Tran master, `Math_Based_Spark_Mat` ...) stay imports. BL2 textures are inlined from BL2's own .tfc files.

Two traps on the way:
- The copier hung BL2's `Mati_Dirtkick2` under Gaige's IMPORT `FX_Shared_Dirt.Materials`, so the WilhelmCopy_
  rename could not move it (package check: "top-level names not of Wilhelm's own"). Fixed with
  `Copier.export_outers` (missing outers are copied as exports even where we hold the path as an import).
- TPS's ParticleSystem sets `MinimumPhysXLevelOverride` (EPSOP_PhysXLevel2): neither the property nor the enum exists
  in BL2, so the tag is skipped on load (enum_audit IGNORED, like WeaponSlot).

- First test: "Bad name index 5304/4925" at package load. The static MIC's FStaticParameterSet (the end of its export)
  kept the source map's FNames; the copier now remaps them (`Copier.remap_static_set`).

**Rockets PASSED (2026-10-04)** (user: "the missiles work now").

### Gate 2b, Wolf's body effects (2026-10-04, in test)

FX_ROOTS now also hold his jets / hover glow / contrail / scanner (`FX_CREA_Drone`, the Surveyor's: BL2 content), the
muzzle blast, digistruct in (`GD_CoordinatedEffects.Digistruct_JackProbe`, BL2's) and out (`Digistruct_Out_Probe`,
TPS-only, its DigistructOut MIC skipped) and his death explosion / smoke. `wilhelm_fx.plan` resolves level by level
(BL2 sources first for every dependency, TPS only for what BL2 lacks; `TundraTrain_Dynamic` added as a source). His
AI's Behavior_CoordinatedEffect_217 is live again. Left out: `Part_VehicleGibs` (its chunk StaticMeshes reference
their materials in native element data the copier does not remap). Sounds: BL2's Loader events are map-cooked
(`bInCookedMap`, no RequiredBank: their media is in each map's bank), so they need his own bank (the Jack mod's
audio pipeline), a separate step.

Earlier note: his jets (`FX_CREA_Drone` Part_Drone_Jet / Part_Probe_HoverJet_Loop), the muzzle blast
(`Part_EXPLoader_Plasma_Blast`), digistruct in / out, the Loader rocket sounds (`Ake_Mon_Loader`), gibs.

## Gate 3: Saint, mounted (started 2026-10-04)

TPS's Saint is not a pawn: `GD_SupportDrone.InteractiveObject.IO_SupportDrone` is an OzSupportDroneDefinition
(TPS-only) spawned by `Projectile_SaintSpawner`, whose native movement glides him between follow points
(`SupportDrone_Socket_1..5`, `_EmergencySocket_1..3`: SocketComponents in Wilhelm's own body composition) within
100-800 u. BL2 has no such class and Python cannot move actors, so (user, 2026-10-04: "Mounted on Wilhelm") Saint is
the pawn's own main-menu Saint, `SkeletalMeshComponent_174` (his mesh, BL2-grafted menu MIC, scale 0.25), shown by
the `IsInMainMenu` switch that BL2 never sets. Build (`wilhelm_skills.SAINT_*`): TPS's `AnimTree_SupportDrone` (BL2
classes) on it, the first follow socket's offset (13.8, -150.2, 92), attachments 45-49 (menu Wolf, four re-rez
particles) moved to switch value 2. `Mods/Enforcer/saint.py`: while one of this player's Wolves is out, the switch is 1
and `Skill_SupportDroneHealthRegen` (HealthPassiveRegenerationRate + Init_SupportDrone_HealingRate) runs on Wilhelm.
Not yet: his hover jet / eye particles (`PS_Saint_HoverJet`, TPS's), his shield bubble, digistruct in (`Digistruct_In_Saint`).

### Gate 3 / 2b, movement from Leon's reverse-engineering (2026-10-06)

Leon (athena dev) handed over his own Wilhelm port's research (`docs/reference/leon_handoff/`). From it:
- Saint (`saint.py`) now runs TPS's OzSupportDrone movement exactly (tps_re_saint.md R2-R5): 2.5 s random socket
  ring over the five follow sockets, zoom sockets on a zoom's rising edge, 105-795 shell, reached-lerp / sphere
  flight with TPS's per-tick accel and damping, facing Wilhelm with pitch +-5 degrees. Not recreated: the geometry
  and line-of-sight socket tests (trace functions have native indices; Python calls drop them).
- Healing: his constraint finding matches ours (HealthStateExpressionEvaluator_1 is TPS's "below 100%").
- Wolf (`wolf.py`) patrols around Wilhelm when idle: hooks on Action_Patrol GetPatrolState (rule 5),
  GetRandomHomeLocation (PlayerMaster branch + AdjustFlyHeight) and PatrolRandom.BeginState, as Leon's port does.
  Watch: Leon measured Wolf up to 2,756 u above the player over cliffs (BL2's GetPointOnGround over high ground).

### Gate 3, Saint as his own pawn (2026-10-06/07)

User, 2026-10-06: Saint as his own actor (option 2; the mounted Saint could not source the heal beam). Then
2026-10-07: "AI pawn", for TPS's crosshair panel ("<player>'s Saint", level, green bar), which BL2 draws only for
ITargetable actors. `saint.py` now:
- Spawns a WillowAIPawn from Wolf's permanent archetype with no controller, dressed from the menu Saint (mesh, AnimSets,
  AnimTree_SupportDrone, materials, scale 0.3). He gets an AIClass copy named "Saint" (Transient, rooted), PlayerMasterPRI,
  Wilhelm's allegiance and level, and DestroyShieldArmor (TPS has no shield, R7.2). TakeDamage is blocked.
  `wolf.is_wolf` skips him by mesh. A SkeletalMeshActorSpawnable is the fallback.
- Movement: PHYS_Flying (a pawn ignores PHYS_Projectile), Velocity toward TPS's next position, Acceleration along it,
  AirSpeed 5000. DesiredRotation is set with Rotation (a pawn turns toward it: stutter).
- Life = the action skill: OnActionSkillStarted / Ended (base and Deathtrap's own), destroyed on the next tick.
  Exit as TPS without Zero Hour: Digistruct_Completed_Part at 0.5, Behavior_Destroy, Jet_End_Saint.
  `wilhelm_audio.stop_saint_jets` adds Probe_Death's four Stop_E_O actions to Jet_End_Saint, because his jet loop
  outlived the actor.
- Body particles from IO_SupportDrone.BodyComposition: shield Small_On (Root, red), Loader eye glow (FX_Eye), Probe
  hover jet (FX_Jet), two PS_Saint_HoverJet (wings). They are pool emitters placed on his sockets every frame.
- Performance: per frame, one find_object by remembered path. The full find_all scan runs only when he is missing or
  the skill has ended: per frame it cost 10-35 fps, and once a second it was a hitch. `body._hitch_report` logs
  "tick cost" when the 1 s tick exceeds 4 ms. menucam moved to WillowGFxMovie3D.InitFromDefinition / Start hooks:
  its two find_all calls a second were a 10-16 ms hitch for every character.
- Package: copied BL2 StaticMeshes get `upk_fix_tps_mesh_copy --bl2 same` after each FX copy. The shield's
  Probe_Shield_Mesh_Plane named TundraTrain's export 5709 in its native material slot and crashed load_package.
- Open: enemies targeting him (untested). His heal beam is in (b97446f: Part_Drone_ShieldBeam from his eye to
  Wilhelm's SnapZoom).

### TPS parity pass, 2026-10-07/08

- **Action skill:** duration 35 s and cooldown 42 s. His class gets his own cooldown pool, `Pool_WilhelmCoolDown`; it used to share Gaige's.
- **Throw-out** (`throw.py`):
  - The cast plays `Anim_ThrowDrones`. At +0.10 s it fires TPS's `Projectile_WolfSpawner` and `Projectile_SaintSpawner`, 19 degrees left and right of his aim.
  - Both spawners use BL2's `RL_Rocket_Child` mesh.
  - Gaige's immediate population spawn and both spawners' own population nodes are stubbed.
  - Wolf spawns at his burst from Python, with the spawner's own factory, and is bound by `SetInstanceData('DeathTrap')`. The graph's offset math put him about 29,000 u off in BL2.
  - Saint spawns at his burst. He holds 2 s, so Wolf comes online first, as in TPS.
- **Drone materials** (`tools/wilhelm_shaders.py`):
  - Wolf and Saint wear their TPS ethereal MICs on TPS's `Master_CreatureEthereal`.
  - The CV converter writes TPS's shaders for them into a `SeekFreeShaderCache` in the package; this is the Lawbringer mod's `nisha_shaders` route.
  - Their digistruct-in effects (`Digistruct_JackProbe`, TPS's `Digistruct_In_Saint`) run at `saint.DIGI_SCALE` 0.33 of TPS's data length, matched by eye; `enforcer digi <scale>` changes it live.
  - The digistruct-OUT material is not copied: its master's path is BL2's too.
- **HUD meter** (`tools/wilhelm_hud.py`, `hud.py`):
  - TPS's bar and Wolf's health and shield clips are cut out of TPS's `UI_HUD.HUD` into one DLC bar clip.
  - The end burst starts 0.65 s before the bar runs out; held until the end, the HUD dropped it first.
- **Voice** (`voice.py`, `reactions.py`):
  - His player dialog group, the PersonalAssistant group and their tags are copied. The copier needs `OBJECT_ARRAYS_IN` `("Nodes", "DialogGroup")`; left raw, `Nodes` gave "Bad export index".
  - His action-skill line and the drones' reactions to the player's kill, crit and low health are fired from Python.
- **Melee** (`melee.py`):
  - The 1st-person unarmed punch is TPS's `Melee_Unarmed`. It was added to his copy of BL2's `1st_Person_Unarmed` set; both sets have the same 47 tracks.
  - Before each melee, the punch entry is swapped by weapon / no weapon. The TPS-only "no weapon" check is gone.
- **Fixes:**
  - The body's IDT_CustomHead / IDT_CustomSkin slots point at his own defaults. TPS's, as shipped by the CV mod, crashed his load with an I/O failure on `CD_Enforcer_Head_Default_SF`.
  - `upk_truncate_array` now shrinks the arrays that enclose a nested array as well.

## TPS parity: his sound (started 2026-10-06)

User, 2026-10-06: audio, animations "and everything" in line with TPS before the skills.
- Banks: `tools/wilhelm_audio.py` renames TPS's own GD_Enforcer_Streaming_SF_SFX (main pack) and _Voice (English(US);
  the player's TPS has no other voice language) to GD_Wilhelm_SF_SFX / _Voice, re-parents 27 TPS-only buses to
  their BL2 ancestors (cv_audio.py), packs the 5 + 619 streamed files; contver.bin = "wilhelm" + Tulip's stamps,
  Config/WillowDlc.ini PackageId 28. Every one of the 136 AkEvents in TPS's file is in those two banks.
- Events: the gate copies all 136 AkEvent exports (none left None); Wolf's four PostAkEvent stubs are live again.
- Mount (`Mods/Enforcer/audio.py`, the Jack mod's dlcbundle.py route): InstallNamedDLC at FrontendGFxMovie:Start,
  GD_Wilhelm_SF waits for it (a bank made before the install stays empty), the native scan's entry dropped at the
  compat pass, RequiredBank bound to Transient.GD_Wilhelm_SF_SFX / _Voice. `enforcer audio [bind]`.
- Next: his dialog groups (voice lines, Wolf and Saint's barks), then animation parity.

## His skill tree, visible (2026-10-04)

`tools/wilhelm_skills.py`: TPS's SkillTree_Enforcer, its four branches, three layouts, the 33 skills with their
helpers and `GD_Enforcer_Skills.Misc` (their attributes) are copied by the gate; `Mods/Enforcer/character.py` points
his class's `SkillTreePath` (a path string) at `GD_Enforcer_Streaming.SkillTree.SkillTree_Enforcer`.
- Root: TPS's Skill_AirPower is a PersonalAssistActionSkill (TPS-only). The copier aliases it to our copy of Gaige's
  Skill_DeathTrap (`Copier.aliases`; a SkillDefinition whose ActionSkillArchetype is the ActionSkill_DeathTrap actor),
  and the gate writes TPS's name, text and his action icon into it. First try aliased the actor itself: crash at
  load, "Failed to find function DoesSkillPassMinGradeTest in DeathtrapActionSkill" (BL2's ActionSkill is an Actor).
  The actor's factory is set on Wolf's balance at build time: Gaige's own skill is never touched now (the runtime
  patch of her shared factory and its co-op limit are gone; `wolf.py` patches only our copy for `enforcer wolf off`).
- Icons: one movie per TPS icon name in GD_Wilhelm_UI (`UI_Wilhelm.<icon>`, Gaige's SkillIcon-Mechro01 /
  AAIcon-MechroAA as templates, TPS's pixels fitted; `tools/wilhelm_ui.py`), imported by the main package; every
  skill's SkillIcon points at its movie.
- 21 TPS-only behaviours (Vengeance Cannon's weapon slot, Hazmat's spread, Wilhelm 2.0's voice flags) are
  Behavior_DebugMessage stubs; DivertPower / VengeanceCannon DamageEvents lose TPS's `SDE_DamagedByUnknown` entry.
- Branch names upper-cased (BL2 style).
- Skills: all three trees work (the skills pass, b056a0f and the Cyber Commando commits before it); points spent
  in Gaige's skills on an older Wilhelm save do not carry over.

## Class mods (2026-10-10, in game since 2026-10-11)

The Jack mod's class-mod system (`Mods/Doppelganger/classmods.py`), adapted in `Mods/Enforcer/classmods.py`.
- **Package** (`tools/wilhelm_gate.py` COM_STARTUP, step 1c from TPS's Startup): his twelve ClassModDefinitions, 41 name
  parts, seven balances + part lists, six pools, the power-core mesh / physics / textures (inlined), the Legendary
  Enforcer's movement skill and Flag_AirpowerActive, the 24 "+N Skill" presentations and five class-mod stat texts BL2
  lacks. TPS's GD_Cork_ClassMods / _ItemGrades / _Itempools are BL2's GD_* (COM_REMAP, imports of BL2's own). Left out on
  purpose (None in the copy): TPS's material instances, the class id, the Eridian Vanquisher's TPS-only stats and name
  part, Weapon_Is_Laser. `tools/wilhelm_package.py` renames the namespaces to GD_Wilhelm_ClassMods / _ItemGrades /
  _Itempools / Item_Wilhelm_ClassMods and the Eridian Vanquisher / Celestial objects to Slayer Of Terramorphous /
  Legendary Enforcer.
- **Runtime**: Projector, Chronicler Of Pandora (Digistruct Peak's "More History of Simulated Violence" reward, Wilhelm
  only), the Tubby Legendary Fighter / Blaster / Golem and the Artificer (9 alignments) are built from his package's
  objects; class id pools, Lobelia / Aster list entries, BL2-master materials (`classmods_looks.py`), presentations,
  sublibraries at his fixed indices (ItemTypes 124, ItemParts 12, Balance 162).
- **Save order** is append-only: `classmods.COM_ORDER`, `BALANCE_ORDER`, the sorted package name parts + `BUILT_PARTS`.
- Console: `enforcer com status | setup | give <name|rarity|all> [level] | slots | card | pres | roll | rot`.

## Answered questions

- `OzWillowAnimNode_OptimizeCondition`: the six nodes become Engine.AnimNodeBlend with a fixed child
  (`tools/wilhelm_gate.py`).
- Saint's heal: TPS's own beam (Skill_SupportDroneHealthRegen's Behavior_FireBeam, `saint.py`, b97446f).
- The TPS-system skills: substituted or retargeted in the skills pass (b056a0f and before).
- His audio banks: TPS's GD_Enforcer_Streaming_SF_SFX / _Voice, renamed to GD_Wilhelm_SF_SFX / _Voice
  (`tools/wilhelm_audio.py`; "TPS parity: his sound" above).


## 2026-11-21: the first-person laser AnimSet moved to a name of his own

The lasers mod owns `Anim_Co_1st_Person.1st_Person_Laser` (user, 2026-11-17: the lasers mod owns all laser content;
all our mods load together and two packages exporting one path replace each other's objects). TPS cooked that set into
his streaming package, so the gate's `Anim_Co_1st_Person` copy carried it (69 exports). Nothing of his references it
(`upk_find_refs`: his first-person hands use `1st_Person_Enforcer_Skills` and `1st_Person_Enforcer_VengeanceCannon`).
`tools/wilhelm_package.py` step 3 renames it to `Anim_Co_1st_Person.1st_Person_Laser_Wilhelm` (SHARED_RENAMES;
children follow, references are by index) and `check()` fails if any `anim_co_1st_person.1st_person_laser` /
`anim_co_1st_person.laser` path is exported. Rebuilt from the existing gate (work/gate, 2026-10-14): same 11,104
exports and 1,283 imports as the installed package, only those 69 paths differ; against the lasers package only the
standard `SeekFreeShaderCache` is shared. The release deltas (Mods/Enforcer/assets) are not rebuilt yet.
