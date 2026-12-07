"""
Gate 1: Wilhelm's own pawn running in Borderlands 2.

    python tools/wilhelm_gate.py [--tps <BorderlandsPreSequel>] [--bl2 <Borderlands 2>] [--install]

Builds work/gate/GD_WilhelmGate_SF.upk: a copy of Gaige's GD_Tulip_Mechro_Streaming_SF (the host, as Jack's
streaming package is) with Wilhelm's pawn archetype, body class, meshes, materials, animations, anim trees and
weapon holds copied in from TPS's GD_Enforcer_Streaming_SF, and his default head from CD_Enforcer_Head_Default_SF.
--install puts it in <BL2>/DLC/Wilhelm/Compat/Content, where the WilhelmGate dev mod loads it by path.
Step 1c also copies his class mods from TPS's Startup (COM_STARTUP; Mods/Enforcer/classmods.py does the runtime half).

Every TPS reference to shared content resolves by path to BL2's own copy in Gaige's package (GD_PlayerShared,
Common_Materials.Player.Master_Player, Anim_1st_Person, D_Attributes ...): his materials are instances of BL2's
Master_Player and so get BL2's shaders. What the gate leaves out becomes None: skills (the pawn's
AbleToFireWhileSprintingSkill), PlayerEvents_Enforcer (the Oz kit's air mask), FX, sounds, dialog. TPS-only
classes in the copied set: the six OzWillowAnimNode_OptimizeCondition nodes become Engine.AnimNodeBlend (their
parent class) fixed on the child BL2 needs; the one OzInstanceDataExpressionEvaluator is not copied.

After the copy, the fixes every Jack copy needed (tools/upktools, forked from the Jack mod):
  upk_fix_skelmesh_copy   bone names, material list, bulk offsets of each copied SkeletalMesh
  upk_fix_aimoffset_names the AimOffset profiles' FNames (a native blob inside a tagged array)
  upk_fix_bpd_tails       BehaviorProviderDefinition variable records
  upk_reinline_from_tps   every copied texture's mips inline, byte-exact from TPS (BL2's CharTextures.tfc
                          is a different file)
  upk_graft_tail          a BL2-compiled static-permutation resource on each copied MIC (Gaige's body MIC's),
                          its texture list pointed at Wilhelm's
then the audits (upk_verify_copy, upk_check_tails, upk_check_imports, upk_check_names) into work/gate/audit.txt.
Each step leaves its own file in work/gate (for bisecting).
"""
import argparse
import os
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
UPK = os.path.join(HERE, "upktools")
sys.path.insert(0, HERE)
sys.path.insert(0, UPK)
import wilhelm_inventory as wi                      # noqa: E402
from upk_dump_props import Pkg                      # noqa: E402
from upk_fix_archetypes import Table, tps_export_entry_pos  # noqa: E402
import upk_copy_exports                             # noqa: E402
import wilhelm_fx                                   # noqa: E402
import wilhelm_skills as ws                         # noqa: E402

TPS_DEFAULT = wi.TPS_DEFAULT
BL2_DEFAULT = wi.BL2_DEFAULT
WORK = os.path.join(REPO, "work", "gate")
OUT_NAME = "GD_WilhelmGate_SF.upk"
GAIGE = "DLC/Tulip/Compat/Content/GD_Tulip_Mechro_Streaming_SF.upk"
GAIGE_SHA1 = "be88eebf14dd1024334d6fa1f007bcdbdb3c06bb"     # stock (the Jack mod's assets_manifest.json source)
STREAMING = "WillowGame/CookedPCConsole/GD_Enforcer_Streaming_SF.upk"
HEAD = "WillowGame/CookedPCConsole/CD_Enforcer_Head_Default_SF.upk"
INSTALL_DIR = "DLC/Wilhelm/Compat/Content"

# what the gate copies from the streaming package: these exports and everything under them
ROOTS = (
    # the two grade attributes TPS cooks into his streaming package (the rest come from TPS's Startup: DIALOG_STARTUP)
    "GD_Enforcer_Skills.SkillGradeModifiers.PowerFist",
    "GD_Enforcer_Skills.SkillGradeModifiers.VengeanceCannon",
    # Power Fist's punch (SpecialMove_PowerFist_Master's Behavior_MeleeAttack.MeleeDefinition: x10 skill damage,
    # radius 300, cone 90, explosive): not reached by the skill tree's roots, so the fist hit for nothing (2026-10-09)
    "GD_Enforcer_Skills.Melee",
    # Vengeance Cannon's shot (cybercommando.py fires it: TPS's weapon in WST_AdditionalMain, its
    # OzVengeanceCannonWeaponTypeDefinition, is TPS-only); its tracer and explosion are BL2 Startup's
    "GD_Enforcer_Skills.Projectiles.Projectile_VengeanceCannon",
    "GD_Enforcer_Streaming.Pawn_Enforcer",
    "GD_Enforcer_Streaming.BodyClass_Enforcer",
    "GD_Enforcer_Streaming.Character",              # AnimTree_Enforcer, AnimTree_EnforcerHands
    "GD_Enforcer_Streaming.AnimTree_VengeanceCannon3rdP",
    "GD_Enforcer_Streaming.WeaponHolds",
    "GD_Enforcer_Streaming.WeaponHolds1st",
    "GD_Enforcer_Streaming.Anims",                  # the weapon holds' special moves
    "GD_Enforcer_Streaming.Anims1st",
    "GD_Enforcer_Streaming.Death_Enforcer",
    "GD_Enforcer_Streaming.Melee",
    "GD_Enforcer_Streaming.FiringModes",
    "Char_Co_Enforcer",                             # body part meshes, arms, materials, textures, physics
    "Anim_Co_Enforcer",
    "Anim_Co_1st_Person",
    "Anim_Co_VengeanceCannon",
    "CD_Heads_Enforcer_MainGame",                   # CubeForCode, the head component's placeholder
    "cd_skins_enforcer_maingame",
    "Anim_Soldier",                                 # TPS's 3-sequence subset of Axton's FP set (his FP melee)
    # his 1st-person unarmed punch: TPS's 1st_Person_Unarmed has it, BL2's same-named set (ours from Gaige's package,
    # WilhelmCopy_ = his alone) does not; same 47 bone tracks in the same order, so the one sequence joins ours (9d)
    "Anim_1st_Person.1st_Person_Unarmed.Melee_Unarmed",
    # his voice and Wolf's / Saint's (2026-10-07): his player dialog group + 4 event tags, the PersonalAssistant
    # group, name tags and 19 event tags; his name tag DialogName_PL_Enforcer comes from TPS's Startup (DIALOG_STARTUP)
    "GD_Cork_Dialog_Player.VOBD_Player_Enforcer",
    "GD_Cork_Dialog_Friend_PA",
) + (
    # gate 2: Wolf (the action skill's native pet slot spawns him from his balance; docs/wilhelm-port.md "Gate 2")
    "GD_Cork_PersonalAssistant",                    # pawn, AI, class, body, anims, flags, pools, shield skill
    "GD_Balance_SkillActors.PersonalAssistant",     # Pawn_Balance_PersonalAssistant
    "Weap_Co_WilhelmDrone",                         # Wolf's and Saint's meshes, physics, materials, textures
    "Common_Co_Materials.MasterMaterials.Master_CreatureEthereal",   # their materials' master (TPS-only)
    "Anim_Co_WilhelmDrone",
    "GD_ProbeShared",                               # TPS's probe enemies' shared body, death, stagger, stances
    "GD_Enforcer_Skills.Projectiles.AirPower_Projectile",
    "GD_Enforcer_Skills.Projectiles.AirPower_Projectile_Corrosive",
    "GD_Enforcer_Skills.Projectiles.Projectile_OmegaStrike",
    "GD_Enforcer_Skills.Projectiles.Projectile_OmegaStrike_Child",
    "GD_Enforcer_Skills.Projectiles.Projectile_WolfSpawner",      # the throw-out (tools/wilhelm_skills.py WOLF_SPAWNER)
    # Saint's digistruct-in: TPS's own curves and timing; its OverrideMaterial (his ethereal TPS material, SKIP_PATHS)
    # comes through None, so the curves run on his current (BL2 Master_Player) material
    "GD_CoordinatedEffects.Digistruct_In_Saint",
    "GD_Enforcer_Skills.Projectiles.Projectile_SaintSpawner",
    "GD_Enforcer_Skills.Projectiles.Energize_Projectile",          # Saint's tree's visuals (dreadnought.py)
    "GD_Enforcer_Skills.Projectiles.ZeroHour_HealingZone",
    "GD_Enforcer_Skills.Projectiles.ZeroHour_HealingZone_InitialFire",
    "GD_Explosions.explosive.Explosion_ExplosiveMaster_Loader_RPG",     # his rockets' damage
    # Kinetic Armor's feedback blast (KineticArmor's Behavior_Explode_0.Definition; TPS-only, so it loaded as None and
    # the skill exploded with nothing, 2026-10-10): its scales name BL2 Startup's explosion particles and camera anims
    "GD_Explosions.explosive.Explosion_Explosive_KineticShieldSkill",
    # Termination Protocols (his FFYL): the nuke's sound projectile and the skill's environment tag (2026-10-10)
    "GD_Enforcer_Skills.Projectiles.Projectile_TerminationProtocols_Audio",
    "GD_Enforcer_Streaming.EnvironmentTags",
    "GD_PlayerVehicleShared.DamageMultipliers.Init_PlayerVehicleProjectileDamage",
    # shared definitions his AI reads, not in Gaige's package (in BL2 they are map-cooked); moved under
    # WilhelmCopy_ by tools/wilhelm_package.py like everything inherited, so they never shadow BL2's
    "GD_RootMotion.RootMotion_Fly",
    "GD_AI_Flags.Misc.Flag_AboveNavMesh",
    "GD_AI_Flags.Misc.Flag_IsFlightModeFlying",
    "GD_PlayerShared.Flags.Flag_MinionIsFlying",
    "GD_DahlFlightSuit.Flags.Flag_IAmOutside",
    "GD_AI_PopulationPoints.BodyTag_Surveyor",
    "GD_PhysicalMaterial_Armor.PhysMats.PhysMat_Armor",
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyShield_CapacityMaxValue",
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyShieldOnIdleRegenDelay",
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyShieldOnIdleRegenRate",
    "GD_Balance_HealthAndDamage.HealthAndDamage.Init_EnemyHealth",
    "GD_Balance_HealthAndDamage.HealthAndDamage.Init_EnemyNonWeaponDamage",
    "D_Attributes.ResourcePoolAttributeTemplate.TemplateMinValue",
    "GD_Balance_HealthAndDamage.AIParameters.Attribute_EnemyShieldMaxValueMultiplier",  # his class's 3rd attribute
    # the attribute variables of his AI and rocket graphs (plain designer attributes with base values, BL2 classes):
    # left out, his fire metronome had no interval (TickInterval 0, its real value is FireDelay = 1.25 s) and he
    # flew at enemies without hurting them (2026-10-04). Skills will modify them once his trees are ported.
    "GD_Enforcer_Skills.Misc.Att_CombatDrone_FireDelay",
    "GD_Enforcer_Skills.Misc.Att_VenomBolts_UseCorrosive",
    "GD_Enforcer_Skills.Misc.Att_VenomBolts_CorrosiveChance",
    "GD_Enforcer_Skills.Misc.Att_FireSupport_DroneBonusDamage",
    "GD_Enforcer_Skills.Misc.Att_Global_RollingThunder_Stacks",
    "GD_Enforcer_Skills.Misc.Att_RollingThunder_StackDamage",
    "GD_Enforcer_Skills.Misc.Init_RollingThunder",
    "D_Attributes.HealthResourcePool.HealthMinValue",
) + ws.ROOTS + ws.SAINT_ROOTS + ws.AA_ROOTS          # his skill tree, Saint, action-skill art (wilhelm_skills.py)
# gate 2b: the effects of Wolf's rockets (the Loader's: TPS's AirPower_Projectile shoots BL2's Loader RPG look).
# tools/wilhelm_fx.py adds every material, texture and mesh these reach that BL2 does not load at startup.
FX_ROOTS = (
    "GD_Enforcer_Skills.Particles.Part_Airpower_Projectile",
    "GD_Enforcer_Skills.Particles.Part_VenomBolt",
    "GD_Enforcer_Skills.Particles.Part_VenomBolt_Impact",
    "FX_CREA_EXPLoader.Particles.Part_EXPLoader_Plasma_Impact",
    "FX_CREA_EXPLoader.Particles.Part_XPLoader_PowerCore_Glint",
    # Wolf's body (pawn particle components): jets, hover glow, contrail, scanner, the muzzle blast of his rockets
    "FX_CREA_Drone.Particles.Part_Drone_Jet",
    "FX_CREA_Drone.Particles.Part_Probe_HoverJet_Loop",
    "FX_CREA_Drone.Particles.Part_Drone_Contrail",
    "FX_CREA_Drone.Particles.Part_Drone_Scanning_Beam",
    "FX_CREA_EXPLoader.Particles.Part_EXPLoader_Plasma_Blast",
    # digistruct in (his AI's Behavior_CoordinatedEffect_217) and out (the desummon anims' notifies)
    "GD_CoordinatedEffects.Digistruct_JackProbe",
    "GD_CoordinatedEffects.Digistruct_Out_Probe",
    # Saint's exit (ServerDestroySupportDrone: this at DrawScale 0.5, then Behavior_Destroy; Leon's R6.2)
    "FX_CREA_Constructor.Particles.Digistruct_Completed_Part",
    # Saint's body (IO_SupportDrone BodyComposition: shield, Saint jets; eye glow + hover jet come with Wolf's) and
    # his heal beam (Skill_SupportDroneHealthRegen's FireMode_ProbeShared_Shield)
    "FX_CREA_Drone.Particles.Part_Drone_Reflective_Shield_Small_On",
    "FX_CO_Enforcer.Particles.PS_Saint_HoverJet",
    "FX_MysteryMeat.Particles.GameData.Part_Drone_ShieldBeam",
    # Saint's tree's visuals (dreadnought.py drives the skills): Energize's flash and zap, Overcharge's nova and the
    # Overcharged screen / body effects (Overcharge_Active's own graph), Zero Hour's explosion and zone ring
    "FX_CO_Enforcer.Particles.PS_Energize_Flash",
    "FX_CO_Enforcer.Particles.PS_Energize_Projectile",
    "FX_CO_Enforcer.Particles.PS_Overcharge_Nova",
    "FX_CO_Enforcer.Particles.PS_Overcharged_3rdPerson",
    "FX_CO_Enforcer.Particles.PS_Overcharged_Screen",
    "FX_CO_Enforcer.Particles.PS_ZeroHour_Explosion",
    "GD_Enforcer_Skills.Particles.Part_ZeroHour_RegenRing",
    # Laser Guided's marker on the painted enemy (hunterkiller.py; TPS: LaserGuided_Target's graph)
    "FX_CO_Enforcer.Particles.PS_LaserGuided_Target",
    # Wolf's shield: his balance's DefaultItemPoolList (TPS: the enemy "Orb Shield", one Tediore enemy grade). BL2 cooks
    # the same pool, balance and definition into map packages only (TundraTrain_Dynamic): BL2's copies, so his pool
    # entry resolves (without it he had a ~1 point shield that "recharged" at once, user 2026-10-09)
    # Vengeance Cannon's first-person mesh (TPS's weapon gestalt at his arms' AdditionalMainWeapon socket; the
    # third-person Skel_VengeanceCannon filled his view, 2026-10-09): copied and converted with its materials
    "Weap_Co_Vengeance.GestaltDef_VengeanceCannon_GestaltSkeletalMesh",
    "GD_ItempoolsEnemyUse.Shields.Pool_Shields_Standard_EnemyUse",
    "GD_ItemGrades.Shields_Enemy.ItemGrade_Gear_Shield_Enemy_Standard",
    "GD_Shields.A_Item_BaseEnemy.Shield_Enemy_Standard",
    # and its size: his Pool_Shield's Init_DroneShield multiplies Init_EnemyShield_CapacityMaxValue, whose level curve
    # (Init_EnemyBaseShieldMaxValue) and per-player term were not copied: None, so his shield was 2 points (the class's
    # x2 alone, 2026-10-09). BL2 cooks the enemy shield formulas into map packages too: its own copies
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyBaseShieldMaxValue",
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyShield_AdditionalShieldCapacityPerPlayer",
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyShield_CapacityMaxValue",
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyShieldOnIdleRegenDelay",
    "GD_Balance_HealthAndDamage.Shields.Init_EnemyShieldOnIdleRegenRate",
    "GD_Balance_HealthAndDamage.AIParameters.Attribute_EnemyShieldMaxValueMultiplier",
    "GD_Balance_HealthAndDamage.AIParameters.Attribute_EnemyShieldOnIdleRegenDelayMultiplier",
    "GD_Balance_HealthAndDamage.AIParameters.Attribute_EnemyShieldOnIdleRegenRateMultiplier",
    "GD_Balance.WeightingPlayerCount.Enemy_HealthBoost_PerPlayerPerPlaythroughByChampion",
    # his death: explosion and gibs
    "FX_CREA_Drone.Particles.Part_Surveyor_Explosion",
    "FX_CREA_EXPLoader.Particles.Part_Loader_Gib_Fire",
    "FX_CREA_EXPLoader.Particles.Part_XPLoaderInjuredState_SmokeEject",
    # Termination Protocols (2026-10-10): the Termovision screen overlay (the skill's Behavior_ScreenParticle_66..71),
    # its sparks and shield shimmer, the nuke (Anim_Injured_Detonate's Behavior_SpawnParticleSystem_2: TPS's
    # Part_VehicleGibs; Wolf's AI names it too), and the aura beams' sound / impact (FiringModeDef_
    # TerminationProtocolsAura, WillowDamageArea_13: BL2 map objects, BL2's copies from Ice_P).
    # Part_VehicleGibs was left out on 2026-10-04 (its chunk StaticMeshes' element materials kept raw indices); BL2's
    # copy (TundraTrain_Dynamic) now goes through step 1b's upk_convert_tps_staticmesh --bl2 like every BL2 mesh here.
    # Henry's shield (BL2's, Outwash_Dynamic) meshes a second element in Mat_Additive_Round, which that map imports:
    # TPS's copy, re-pointed after step 2 (fill_mesh_elements)
    "FX_CO_Enforcer.Particles.PS_Termovision_Screen",
    "FX_CO_Enforcer.Particles.PS_TerminationProtocol_Sparks",
    "FX_CREA_Stalker.Particles.Part_HenryShieldRecharge",
    "FX_CREA_Stalker.Materials.Mat_Additive_Round",
    "FX_VEH_Shared.Particles.Transfer.Part_VehicleGibs",
    "GD_Explosives.FiringModes.FiringModeSoundDef_ShockBarrelBeam",
    "GD_Impacts.ExplosiveImpacts.ExplosiveImpactShock32",
)
# objects the copied effects name that stay imports by path (the copier would otherwise null a source export it does
# not copy): the shock barrel's beam sounds are map-cooked AkEvents whose media sits in each map's own bank, so a copy
# of ours would be silent; imported, they play wherever BL2 has shock barrels loaded (as the whole sound definition
# did while it was an import, before 2026-10-10)
FX_IMPORTS = (("Ake_Exp_Objects.Ak_Play_Barrel_Shock_Lightning_Start", "Engine.AkEvent"),
              ("Ake_Exp_Objects.Ak_Play_Barrel_Shock_Lightning_Stop", "Engine.AkEvent"))
# BL2 packages that cook the Loader's effects (his boss arena) and the one smoke texture it lacks, searched in order
BL2_FX_SOURCES = ("Boss_Cliffs_CombatLoader", "TundraTrain_Dynamic", "Grass_P",   # TundraTrain: the Surveyor drones
                  "Ice_P",                    # the shock barrel's beam sound and impact (Termination Protocols' aura)
                  "Outwash_Dynamic")          # Henry's shield recharge (Termination Protocols)
# exports under the roots that are not copied by path: the drone instances of TPS's Master_CreatureEthereal (BL2
# has no such master and no shaders for it; the drones draw their _Menu instances of BL2's Master_Player until
# the ethereal look is ported) and the digistruct-out one (gate 2b)
# Wolf's and Saint's own ethereal materials are copied (2026-10-08, user: "Port TPS materials"): their master
# Common_Co_Materials...Master_CreatureEthereal (a TPS-only path, WilhelmCopy_ in the package) with TPS's shaders
# converted into his package's cache (tools/wilhelm_shaders.py). The digistruct-out one stays out: its master sits at
# Common_Materials.Creature.Master_CreatureDigistruct, a path BL2 cooks too (Common_Materials keeps its name).
SKIP_PATHS = ("Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_CombatDrone_DigistructOut",)
# a copied mesh's material list replaced (its own names TPS-only materials)
MESH_MATERIALS = {
    "Weap_Co_WilhelmDrone.Mesh.Skel_Wilhelm_CombatDrone": ["Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_CombatDrone"],
    "Weap_Co_WilhelmDrone.Mesh.Skel_Wilhelm_SupportDrone": ["Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_SupportDrone"],
}
# TPS-only behaviours inside a copied graph: copied, emptied and re-classed (their class import overwritten by
# STALE_IMPORTS) so the graph keeps a real, harmless node where TPS had one (the Jack mod's retype pass).
# OzBehavior_TeleportDoppel: Wolf's leash teleport (the mod leashes him from Python instead).
# PlayerBehavior_UnlockAchievement_0: TPS's WA_CS_Wilhelm, a value BL2's achievement enum lacks (tools/enum_audit.py):
# loaded as garbage it could unlock one of BL2's Steam achievements
# The probe shield hit region's eye reaction: its flag, gore projectile and special move are TPS Loader objects not
# copied (None), so the three behaviours are emptied rather than run on None.
_SHIELD_HIT = "GD_ProbeShared.HitRegions.HitRegion_ProbeShared_Shield.BehaviorProviderDefinition_0."
NEUTRALIZE = ("GD_Cork_PersonalAssistant.AI.WillowAIDef_PersonalAssistant.AIBehaviorProviderDefinition_1.OzBehavior_TeleportDoppel_0",
              "GD_Cork_PersonalAssistant.AI.WillowAIDef_PersonalAssistant.AIBehaviorProviderDefinition_1.PlayerBehavior_UnlockAchievement_0",
              _SHIELD_HIT + "Behavior_SetFlag_0", _SHIELD_HIT + "Behavior_SpawnProjectile_103",
              _SHIELD_HIT + "Behavior_SpecialMove_2721")
# (his AI's four sound posts, Behavior_PostAkEvent_1196..1199, were stubbed until his sound events were copied, 2026-10-06)
# copied under another name: TPS's subset of Axton's set must never stand in for Axton's own Anim_Soldier
RENAMES = {"Anim_Soldier": "Anim_EnforcerSoldier"}
# exports under the roots that are not copied (their class does not exist in BL2; references become None)
SKIP_CLASSES = ("OzInstanceDataExpressionEvaluator",)
HEAD_PATHS = ("CD_Heads_Enforcer_MainGame.Skel_Enf000", "Char_Co_Enforcer.Material.Mati_Enforcer_Head",
              "Char_Co_Enforcer.Textures.WilhelmHead_DIFF", "Char_Co_Enforcer.Textures.WilhelmHead_NORM")
# TPS's anim-tree condition nodes -> AnimNodeBlend fixed on one child (0 = FALSE, 1 = TRUE); their own
# properties are dropped (BL2's AnimNodeBlend has none of them)
OPTIMIZE_NODES = {
    "GD_Enforcer_Streaming.Character.AnimTree_Enforcer.OzWillowAnimNode_OptimizeCondition_1": 0,     # IsUsingVehicle
    "GD_Enforcer_Streaming.Character.AnimTree_Enforcer.OzWillowAnimNode_OptimizeCondition_135": 1,   # UseDefaultGravity
    "GD_Enforcer_Streaming.Character.AnimTree_Enforcer.OzWillowAnimNode_OptimizeCondition_2": 0,     # FiringAndSprinting
    "GD_Enforcer_Streaming.Character.AnimTree_EnforcerHands.OzWillowAnimNode_OptimizeCondition_0": 1,  # UseDefaultGravity
    "GD_Enforcer_Streaming.Character.AnimTree_EnforcerHands.OzWillowAnimNode_OptimizeCondition_1": 0,  # FiringAndSprinting
    "GD_Enforcer_Streaming.Character.AnimTree_EnforcerHands.OzWillowAnimNode_OptimizeCondition_16": 0,  # FiringAndSprinting
}
OZ_NODE_PROPS = {"Condition", "CheckRate", "BlendTime", "BlendOutTime", "LastCheckTime"}
# the BL2-compiled donor tail for Wilhelm's Master_Player instances, and the texture roles it lists
MIC_DONOR = "Tulip_Char_Mechromancer.Materials.Mati_MechromancerBody"
# Gaige's own body textures in the donor's list (it also lists engine textures - a flat normal stub, the
# digistruct fire tile - which stay)
_G = "Tulip_Char_Mechromancer.Textures.MechromancerBody"
_W = "Char_Co_Enforcer.Textures.Wilhelm"
MICS = {
    "Char_Co_Enforcer.Material.Mati_Enforcer_Body": {_G + "_Dif": _W + "Body_DIFF", _G + "_Msk": _W + "Body_MASK",
                                                     _G + "_Nrm": _W + "Body_NORM"},
    "cd_skins_enforcer_maingame.Mati_Default_Body": {_G + "_Dif": _W + "Body_DIFF", _G + "_Msk": _W + "Body_MASK",
                                                     _G + "_Nrm": _W + "Body_NORM"},
    "Char_Co_Enforcer.Material.Mati_Enforcer_Head": {_G + "_Dif": _W + "Head_DIFF", _G + "_Nrm": _W + "Head_NORM"},
    # the drones' Master_Player instances (TPS's own menu look: diffuse + normal, no mask)
    "Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_CombatDrone_Menu": {
        _G + "_Dif": "Weap_Co_WilhelmDrone.Textures.WilhDrone_D", _G + "_Nrm": "Weap_Co_WilhelmDrone.Textures.WilhDrone_N"},
    "Weap_Co_WilhelmDrone.Materials.Mati_Wilhelm_SupportDrone_Menu": {
        _G + "_Dif": "Weap_Co_WilhelmDrone.Textures.WilhDrone_Support_D",
        _G + "_Nrm": "Weap_Co_WilhelmDrone.Textures.WilhDrone_Support_N"},
}
# the pawn's on-demand marker (not copied, so None after the copy): Gaige's, the package BL2 loads her data from
MARKER = ("GD_Enforcer_Streaming.Pawn_Enforcer", None, "GD_Tulip_Mechro_Streaming.Marker.MechromancerMarker")
# arrays whose only elements became None in the copy (TPS-only attributes, his dialog group, breathing sounds):
# emptied rather than left holding None for native code to walk
EMPTY_ARRAYS = (("GD_Enforcer_Streaming.Pawn_Enforcer", "AttributeStartingValues"),
                # Wolf's enemy shield pool is copied now (FX_ROOTS, BL2's own copy); his and Wilhelm's DialogGroups /
                # PainDialogLines stay: their dialog is copied (ROOTS, DIALOG_STARTUP)
                ("GD_Enforcer_Streaming.BodyClass_Enforcer", "BreathingLoops"))
# TPS Startup objects his dialog needs (step 1c): his player name tag (BodyClass_Enforcer.DialogName)
DIALOG_STARTUP = ("GD_Cork_Dialog_Player.VOBD_Player_Enforcer.DialogName_PL_Enforcer",
                  # his skills' grade attributes (InventoryAttributeDefinition: the player's grade in a skill, the
                  # shape of BL2's own GD_*_Skills.SkillGradeModifiers.*): TPS keeps 24 in Startup, so every import of
                  # one was None. Wolf's Init_DroneShield / Att_TotalHealthBonusFromSkills read ManandMachine and
                  # Fortify, Init_Wilhelm20_ModLevel all of them (2026-10-09)
                  "GD_Enforcer_Skills.SkillGradeModifiers")
# effects TPS cooks into its Startup (step 1c, with every material / texture they reach that BL2's Startup lacks:
# tools/wilhelm_fx.closure over TPS's Startup). The Vengeance Cannon's muzzle flash (cybercommando.py): TPS's
# WT_Vengeance_Cannon.MuzzleFlashPSTemplates names gd_co_effects.Laser.Laser_Muzzles_Basic, whose incendiary entry is
# this system (2026-10-10). Its four materials and the static-permutation MIC Mati_Laser_New_MuzzleSide are TPS-only:
# their shaders come from TPS Startup's own cache (tools/wilhelm_shaders.py merges it into the package's). The MIC is
# copied, not swapped for its parent: its static set turns sw_UseAngleFade on (the parent's is off), it lists no
# textures, and the copier re-indexes its static parameter names (checked: static_set_audit, audit.txt)
STARTUP_FX_ROOTS = ("FX_CO_Wep_Laser.Particles.Muzzle.Part_Laser_Muzzle_Incendiary",)
# his class mods (2026-10-10; Mods/Enforcer/classmods.py does the runtime half): TPS's twelve Enforcer COMs as TPS's
# Startup cooks them - definitions with their behaviour graphs and card blurbs, the 41 name parts, the seven balances and
# part lists, the six rarity pools, the Legendary Enforcer's movement skill and the flag it waits on (Wolf and Saint out,
# set from Python), the power-core mesh, physics and textures, the "+N Skill" card texts and the five class-mod stat
# texts BL2's ClassModOverridePresentationList lacks (Mauler's spread and accuracy maximum, Golem's regeneration,
# Howitzer's explosive and Scorcher's incendiary damage). TPS's GD_Cork_ClassMods / _ItemGrades / _Itempools are BL2's
# GD_ClassMods / _ItemGrades / _Itempools (same objects, other name: COM_REMAP, the Jack mod's v70 route), so the shared
# parts, part lists and stat formulas are imports of BL2's own. Not copied, so None until classmods.py fills them: the
# twelve TPS material instances (static permutations no BL2 cache holds; each definition gets a runtime instance of
# BL2's Master_ClassMod_02 with TPS's parameters instead), the class id (runtime), the Eridian Vanquisher's TPS-only stats
# and name part (BL2's Slayer Of Terramorphous ones at runtime) and Weapon_Is_Laser (TPS-only: the Blaster becomes
# all weapons, the user's spec).
_COM_BAL = "GD_Cork_ItemGrades.ClassMods.BalDef_ClassMod_Enforcer"
_COM_POOL = "GD_Cork_Itempools.ClassModPools.Pool_ClassMod_Enforcer_"
COM_MESH = "Item_Co_ClassMods.Mesh.Skel_Wilhelm_Powercore"
COM_TEXTURES = tuple("Item_Co_ClassMods.Texture.Wilhelm_Powercore_" + k for k in ("Dif", "Mask", "Nrm"))
COM_MASTER = ("Common_Materials.Items.Master_ClassMod_02", "Engine.Material")    # the mesh's slot (BL2 Startup)
COM_STARTUP = (("GD_Cork_ClassMods_SMJ.A_Item_Enforcer", "GD_Cork_ClassMods_SMJ.Prefix_Enforcer",
                "GD_Cork_ClassMods_SMJ.Misc.Skill_LegendaryEnforcer", "GD_Enforcer_Skills.Misc.Flag_AirpowerActive",
                _COM_BAL)
               + tuple(f"{_COM_BAL}_{k}" for k in ("01_Common", "02_Uncommon", "03_Rare", "04_VeryRare", "05_Legendary",
                                                    "06_EridianVanquisher"))
               + tuple(_COM_POOL + k for k in ("01_Common", "02_Uncommon", "03_Rare", "04_VeryRare", "05_Legendary",
                                               "06_EridianVanquisher"))
               + (COM_MESH, "Item_Co_ClassMods.Physics.Wilhelm_Powercore_Physics") + COM_TEXTURES
               + ("GD_AttributePresentation.Skills_Enforcer",)
               + tuple("GD_AttributePresentation.ClassMods_Only.AttrPresent_" + k
                       for k in ("WeaponSpread", "AccuracyMaxValue", "HealthPassiveRegenerationRate",
                                 "InstigatedExplosiveDamageModifier", "InstigatedIncendiaryDamageModifier")))
COM_REMAP = {"GD_Cork_ClassMods": "GD_ClassMods", "GD_Cork_ItemGrades": "GD_ItemGrades",
             "GD_Cork_Itempools": "GD_Itempools"}


def _remap(path, remap):
    head, sep, rest = path.partition(".")
    return remap.get(head, head) + sep + rest
# class imports nothing uses once the nodes are retyped; their entries are overwritten with a copy of a resolvable
# import (the upk_dedupe_packages way) so the table names no class BL2 lacks
STALE_IMPORTS = {"WillowGame.OzWillowAnimNode_OptimizeCondition": "Engine.AnimNodeBlend",
                 "WillowGame.OzBehavior_TeleportDoppel": "WillowGame.Behavior_DebugMessage",
                 **{c: "WillowGame.Behavior_DebugMessage" for c in ws.TPS_ONLY_CLASSES}}


def log(msg):
    print(msg, flush=True)
    with open(os.path.join(WORK, "build.log"), "a", encoding="utf-8") as fh:
        fh.write(msg + "\n")


def tool(name, *args, check=True):
    """Run one of the forked package tools; its output goes to build.log."""
    cmd = [sys.executable, os.path.join(UPK, name + ".py"), *map(str, args)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    with open(os.path.join(WORK, "build.log"), "a", encoding="utf-8") as fh:
        fh.write(f"$ {name} {' '.join(map(str, args))}\n{r.stdout}{r.stderr}\n")
    if check and r.returncode != 0:
        raise SystemExit(f"{name} failed ({r.returncode}):\n{(r.stdout + r.stderr)[-3000:]}")
    return r.stdout


def sha1(path):
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ step helpers
def copy_targets(src):
    """Export paths under ROOTS, minus the classes BL2 cannot load."""
    paths = [src.full_path(j + 1) for j in range(len(src.exports))]
    out, skipped = [], []
    for j, p in enumerate(paths):
        if not any(p == r or p.startswith(r + ".") for r in ROOTS):
            continue
        if src.class_of(j + 1).split(".")[-1] in SKIP_CLASSES or p in SKIP_PATHS:
            skipped.append(p)
            continue
        out.append(p)
    # an export under a skipped one would lose its outer: skip those too
    out = [p for p in out if not any(p.startswith(s + ".") for s in skipped)]
    return out, skipped


# PhysicsAssetInstance.Constraints holds RB_ConstraintInstance objects; the copier's catalogue calls the name
# "mixed" (AnimNodeBlendBySpeed.Constraints is floats) and left it raw. Listed as objects, the copier's own range
# check still leaves any float array raw (a float's bits are never all valid export/import indices).
upk_copy_exports.OBJECT_ARRAYS.add("Constraints")


def copy(ours, source, out, paths, renames=None, export_outers=False, aliases=None, import_remap=None):
    c = upk_copy_exports.Copier(ours, source)
    c.renames = dict(renames or {})
    c.export_outers = export_outers
    c.aliases = dict(aliases or {})
    c.import_remap = dict(import_remap or {})
    data = c.copy(paths, children=False)
    with open(out, "wb") as fh:
        fh.write(data)
    with open(os.path.join(WORK, "copy_notes.txt"), "a", encoding="utf-8") as fh:
        fh.write(f"==== {os.path.basename(source)} -> {os.path.basename(out)}: {len(paths)} exports\n")
        fh.writelines(f"added import {a}\n" for a in c.added_imports)
        fh.writelines(f"note {n}\n" for n in c.notes)
    log(f"  copied {len(paths)} exports from {os.path.basename(source)}; {len(c.added_imports)} imports added, "
        f"{len(c.notes)} notes (copy_notes.txt)")
    return c


def skelmesh_material_paths(src_path, mesh_path):
    """The material paths a source SkeletalMesh's native block lists, in order."""
    import upk_fix_skelmesh_copy as fsc
    p = fsc.Package(src_path)
    e, pe, t = fsc.trailer(p, mesh_path)
    (mpos, nmat), bones, nim = fsc.layout(p, t)
    pk = Pkg(src_path)
    return [pk.full_path(struct.unpack_from("<i", t, mpos + 4 + 4 * k)[0]) for k in range(nmat)]


def ensure_names_and_imports(path, names, imports):
    """Names and imports the later in-place steps need, while the tables still sit at EOF."""
    tab = Table(open(path, "rb").read())
    for n in names:
        tab.ensure_name(n)
    pk = Pkg(path)
    have = {pk.full_path(-(i + 1)) for i in range(len(pk.imports))}
    for class_pkg, class_name, outer_path, name in imports:
        full = f"{outer_path}.{name}"
        if full in have:
            continue
        outer = -([pk.full_path(-(i + 1)) for i in range(len(pk.imports))].index(outer_path) + 1)
        tab.add_import(class_pkg, class_name, outer, name)
        log(f"  added import {full} [{class_name}]")
    tab.write_header()
    with open(path, "wb") as fh:
        fh.write(bytes(tab.t))


def tagged_entries(t, names, p, end):
    """[(name, type, start, end)] of the top-level tagged properties from p; the None terminator's start last."""
    out = []
    while p < end:
        nm = names[struct.unpack_from("<i", t, p)[0]]
        if nm == "None":
            out.append(("None", None, p, p + 8))
            return out
        ty = names[struct.unpack_from("<i", t, p + 8)[0]]
        size = struct.unpack_from("<i", t, p + 16)[0]
        q = p + 24
        if ty == "StructProperty" or ty == "ByteProperty":
            q += 8
        q += 1 if ty == "BoolProperty" else size
        out.append((nm, ty, p, q))
        p = q
    raise ValueError("no None terminator")


def retype_optimize_nodes(src_path, out_path):
    """OzWillowAnimNode_OptimizeCondition -> Engine.AnimNodeBlend: class index re-pointed, the Oz-only tags
    dropped, Child2Weight / Child2WeightTarget and the children's Weight set for the chosen child. The new data
    goes to EOF (export re-pointed); relayout afterwards."""
    pk = Pkg(src_path)
    data = bytearray(pk.t)
    names = pk.names
    ni = {n: i for i, n in enumerate(names)}
    blend = [i for i in range(len(pk.imports)) if pk.full_path(-(i + 1)) == "Engine.AnimNodeBlend"]
    if not blend:
        raise SystemExit("Engine.AnimNodeBlend is not imported")
    blend_idx = -(blend[0] + 1)
    for path, child in OPTIMIZE_NODES.items():
        j = pk.find(path)
        cls, sup, outer, name, size, off = pk.exports[j - 1]
        t = pk.t
        entries = tagged_entries(t, names, off + 4, off + size)
        body = bytearray()
        have = set()
        for nm, ty, a, b in entries:
            if nm in OZ_NODE_PROPS:
                continue
            if nm in ("Child2Weight", "Child2WeightTarget"):
                have.add(nm)
                body += t[a:a + 24] + struct.pack("<f", float(child))
                continue
            if nm == "Children":
                blk = bytearray(t[a:b])
                # Children: array of AnimBlendChild structs; set each element's Weight tag
                count = struct.unpack_from("<i", blk, 24)[0]
                q = 28
                for k in range(count):
                    for cn, cty, ca, cb in tagged_entries(bytes(blk), names, q, len(blk)):
                        if cn == "Weight" and cty == "FloatProperty":
                            struct.pack_into("<f", blk, ca + 24, 1.0 if k == child else 0.0)
                        if cn == "None":
                            q = cb
                body += blk
                continue
            if nm == "None":
                for want in ("Child2Weight", "Child2WeightTarget"):
                    if want not in have:
                        body += struct.pack("<iiiiii", ni[want], 0, ni["FloatProperty"], 0, 4, 0) + struct.pack("<f", float(child))
                body += t[a:b]
                tail = t[b:off + size]
                break
            body += t[a:b]
        blob = bytes(t[off:off + 4]) + bytes(body) + bytes(tail)
        new_off = len(data)
        data += blob
        epos = tps_export_entry_pos(pk, j)
        struct.pack_into("<i", data, epos, blend_idx)
        struct.pack_into("<ii", data, epos + 32, len(blob), new_off)
        log(f"  {path.split('.')[-1]} -> AnimNodeBlend on child {child} ({size} -> {len(blob)} B)")
    with open(out_path, "wb") as fh:
        fh.write(bytes(data))


# His posture nodes -> plain AnimNodeBlendList, their child picked from Python (cybercommando.keep_posture). BL2's
# AnimNodeBlendByPosture native picks Sprinting from Pawn.bIsSprinting, the same value BL2's
# WillowWeapon::IsCrosshairEnabled hides the crosshair on; TPS shows his crosshair for the whole sprint with Shock
# Absorbers (CanFireWhileSprintingSkill, its exe 2026-10-14), so the mod zeroes bIsSprinting then, and his sprint pose
# must come from the controller's bInSprintState instead.
POSTURE_NODES = ("GD_Enforcer_Streaming.Character.AnimTree_EnforcerHands.AnimNodeBlendByPosture_3",
                 "GD_Enforcer_Streaming.Character.AnimTree_EnforcerHands.AnimNodeBlendByPosture_64",
                 "GD_Enforcer_Streaming.Character.AnimTree_Enforcer.AnimNodeBlendByPosture_0")
POSTURE_ONLY_PROPS = {"bZeroPostSprintBlendWhenFiring"}


def retype_posture_nodes(src_path, out_path):
    """AnimNodeBlendByPosture -> Engine.AnimNodeBlendList (its parent class): class index re-pointed, the
    posture-only tag dropped. The new data goes to EOF (export re-pointed); relayout afterwards."""
    pk = Pkg(src_path)
    data = bytearray(pk.t)
    names = pk.names
    lst = [i for i in range(len(pk.imports)) if pk.full_path(-(i + 1)) == "Engine.AnimNodeBlendList"]
    if not lst:
        raise SystemExit("Engine.AnimNodeBlendList is not imported")
    list_idx = -(lst[0] + 1)
    for path in POSTURE_NODES:
        j = pk.find(path)
        cls, sup, outer, name, size, off = pk.exports[j - 1]
        t = pk.t
        body = bytearray()
        tail = b""
        for nm, ty, a, b in tagged_entries(t, names, off + 4, off + size):
            if nm in POSTURE_ONLY_PROPS:
                continue
            body += t[a:b]
            if nm == "None":
                tail = t[b:off + size]
                break
        blob = bytes(t[off:off + 4]) + bytes(body) + bytes(tail)
        new_off = len(data)
        data += blob
        epos = tps_export_entry_pos(pk, j)
        struct.pack_into("<i", data, epos, list_idx)
        struct.pack_into("<ii", data, epos + 32, len(blob), new_off)
        log(f"  {path.split('.')[-1]} ({path.split('.')[-2]}) -> AnimNodeBlendList ({size} -> {len(blob)} B)")
    with open(out_path, "wb") as fh:
        fh.write(bytes(data))


def overwrite_stale_imports(src_path, out_path):
    pk = Pkg(src_path)
    data = bytearray(pk.t)
    n = struct.unpack_from("<i", data, 12)[0]
    io = struct.unpack_from("<IiiiIiIIIiiI", data, 16 + n)[6]
    paths = [pk.full_path(-(i + 1)) for i in range(len(pk.imports))]
    for stale, good in STALE_IMPORTS.items():
        if stale not in paths:
            continue
        si = paths.index(stale)
        users = [pk.full_path(j + 1) for j in range(len(pk.exports)) if pk.exports[j][0] == -(si + 1)]
        if users:
            raise SystemExit(f"{stale} is still the class of {users[:5]}")
        gi = paths.index(good)
        data[io + 28 * si:io + 28 * si + 28] = data[io + 28 * gi:io + 28 * gi + 28]
        log(f"  import #{si + 1} {stale} -> copy of {good}")
    with open(out_path, "wb") as fh:
        fh.write(bytes(data))


def set_vector(src_path, out_path, export, prop, xyz):
    """A top-level Vector struct property's three floats, in place (upk_set_prop.find_prop missed Translation on a
    SkeletalMeshComponent; the tag walker here finds it)."""
    pk = Pkg(src_path)
    j = pk.find(export)
    _cls, _sup, _outer, _name, size, off = pk.exports[j - 1]
    hdr = 8 if wi.is_component(pk.class_of(j)) else 4
    hits = [a for nm, ty, a, _b in tagged_entries(pk.t, pk.names, off + hdr, off + size)
            if nm == prop and ty == "StructProperty"]
    if not hits:
        raise SystemExit(f"{export}: no {prop} tag")
    at = hits[0] + 24 + 8                                   # tag header, struct name
    data = bytearray(pk.t)
    struct.pack_into("<3f", data, at, *xyz)
    with open(out_path, "wb") as fh:
        fh.write(bytes(data))


def skill_icons(src_path, out_path, tps):
    """Every copied skill's SkillIcon -> its movie in GD_Wilhelm_UI (UI_Wilhelm.<TPS icon name>, tools/wilhelm_ui.py),
    imported here; same-size edits. Tables must sit at EOF."""
    from upk_set_prop import find_prop
    icons = ws.skills(tps)
    tab = Table(open(src_path, "rb").read())
    pk = Pkg(src_path)
    have = {pk.full_path(-(i + 1)): -(i + 1) for i in range(len(pk.imports))}
    pkg_idx = have.get(ws.UI_PACKAGE) or tab.add_import("Core", "Package", 0, ws.UI_PACKAGE)
    movie = {}
    for icon in sorted(set(icons.values())):
        movie[icon] = have.get(f"{ws.UI_PACKAGE}.{icon}") or tab.add_import("GFxUI", "SwfMovie", pkg_idx, icon)
    tab.write_header()
    with open(out_path, "wb") as fh:
        fh.write(bytes(tab.t))
    pk = Pkg(out_path)
    data = bytearray(pk.t)
    done = 0
    for skill, icon in icons.items():
        at = find_prop(pk, pk.find(skill), "SkillIcon")
        if at is None:
            log(f"  {skill}: no SkillIcon tag; skipped")
            continue
        struct.pack_into("<i", data, at, movie[icon])
        done += 1
    with open(out_path, "wb") as fh:
        fh.write(bytes(data))
    log(f"  {done} skills -> {len(movie)} icon movies in {ws.UI_PACKAGE}")


def export_import_twins(path):
    """Object paths (packages aside) held both as an export and as an import: references to the import stay None."""
    pk = Pkg(path)
    exports = {pk.full_path(j + 1): j + 1 for j in range(len(pk.exports))}
    return sorted(p for i in range(len(pk.imports)) for p in [pk.full_path(-(i + 1))]
                  if p in exports and not pk.class_of(exports[p]).endswith("Package"))


def parse_audit(path, prefixes):
    """Every copied export's tagged block must parse to its None terminator inside the export."""
    pk = Pkg(path)
    bad = []
    for j in range(len(pk.exports)):
        p = pk.full_path(j + 1)
        if not p.startswith(prefixes) or pk.class_of(j + 1) == "Class":
            continue
        cls, sup, outer, name, size, off = pk.exports[j]
        hdr = 8 if wi.is_component(pk.class_of(j + 1)) else 4
        try:
            end = wi._props_end(pk, off + hdr, off + size)
            wi.read_props(pk, off + hdr, end)
            if end > off + size:
                bad.append(f"{p}: tags run past the export ({end - off} of {size} B)")
        except Exception as e:  # noqa: BLE001
            bad.append(f"{p}: {e!r}")
    return bad


def _int4_arrays(pk, idx):
    """{tag path: [ints]} of every 4-byte-element array in an export's tags, structs and struct arrays included."""
    out = {}
    _, _, _, _, size, off = pk.exports[idx - 1]
    t = pk.t

    def walk(q, end, prefix):
        while q + 8 <= end:
            name, q = pk.fname(q)
            if name == "None":
                return q
            typ, q = pk.fname(q)
            sz, ai = struct.unpack_from("<ii", t, q)
            q += 8
            key = f"{prefix}{name}" + (f"[{ai}]" if ai else "")
            if typ == "StructProperty":
                sname, q = pk.fname(q)
                if sname not in wi.ATOMIC:
                    try:
                        walk(q, q + sz, key + ".")
                    except Exception:  # noqa: BLE001
                        pass
                q += sz
            elif typ == "ByteProperty":
                q += 8 + sz
            elif typ == "BoolProperty":
                q += 1
            elif typ == "ArrayProperty":
                n = struct.unpack_from("<i", t, q)[0]
                if n and sz - 4 == 4 * n:
                    out[key] = list(struct.unpack_from(f"<{n}i", t, q + 4))
                elif n and wi._tagged_at(pk, q + 4):
                    e = q + 4
                    for k in range(n):
                        try:
                            e = walk(e, q + sz, f"{key}[{k}].")
                        except Exception:  # noqa: BLE001
                            break
                q += sz
            else:
                q += sz
        return q
    try:
        walk(off + (8 if wi.is_component(pk.class_of(idx)) else 4), off + size, "")
    except Exception:  # noqa: BLE001
        pass
    return out


def int_array_audit(path, source, prefixes):
    """A copied array whose source values are all small non-negative ints (node indices, counts) must come through
    unchanged: a change means the copier took ints for object references (Wolf's AI tree Children, 2026-10-04).
    Object references that happen to be small export numbers in the source would show here too; none so far."""
    ours, src = Pkg(path), Pkg(source)
    have = {ours.full_path(j + 1): j + 1 for j in range(len(ours.exports))}
    bad = []
    for j in range(1, len(src.exports) + 1):
        p = src.full_path(j)
        if not p.startswith(prefixes) or p not in have:
            continue
        a, b = _int4_arrays(src, j), _int4_arrays(ours, have[p])
        for key, sv in a.items():
            if key in b and b[key] != sv and all(0 <= v < 64 for v in sv):
                bad.append(f"{p}.{key}: {sv[:8]} -> {b[key][:8]}")
    return bad


def startup_bl2_refs(src, paths, bl2_have, bl2_root, remap=None):
    """[(path, class)] of the objects BL2 always has loaded (its Startup / WillowGame exports) that the copied exports
    `paths` of a TPS Startup-like source name (tags and material texture lists) as source EXPORTS. With `remap` (leading
    package -> BL2's, the copier's import_remap) a reference is looked up, and returned, under its BL2 path."""
    refs = set()
    for p in paths:
        j = src.find(p)
        try:
            wilhelm_fx._refs(wi.export_props(src, j), refs)
        except Exception:  # noqa: BLE001
            pass
        refs.update(wilhelm_fx.material_tail_textures(src, j))
    exported = {src.full_path(j + 1) for j in range(len(src.exports))}
    taken = set(paths)
    want = sorted({_remap(r, remap or {}) for r in refs
                   if _remap(r, remap or {}) in bl2_have and r not in taken and r in exported})
    out = []
    for name in ("Startup", "WillowGame"):
        pk = Pkg(wilhelm_fx.cooked(bl2_root, name))
        at = {}
        for j in range(len(pk.exports), 0, -1):
            at[pk.full_path(j)] = j
        for r in want:
            if r in at and r not in {o for o, _ in out}:
                out.append((r, pk.class_of(at[r])))
    return out


def fill_mesh_elements(path, sources):
    """Every StaticMesh element / BodySetup that is None in our file but names an object in its BL2 source that we now
    hold (by path) is pointed at ours, in place. [(source package, [mesh paths])]; returns ['mesh: path']."""
    sys.path.insert(0, os.path.join(os.path.dirname(REPO), "borderlands2-claptastic-voyage-mod", "tools"))
    import cv_staticmesh as sm
    from cvpkg import Package
    ours = Package(path)
    have = {ours.path(x.index): x.index for x in ours.exports}
    have.update({ours.path(-(i + 1)): -(i + 1) for i in range(len(ours.imports))})
    done = []
    for src_path, meshes in sources:
        src = Package(src_path)
        sidx = {src.path(x.index): x.index for x in src.exports}
        for mesh in meshes:
            a, b = src.exports[sidx[mesh] - 1], ours.exports[have[mesh] - 1]
            fa = sm.parse(bytes(src.buf), sm.native_start(src, sidx[mesh]), a.off + a.size, tps=False)
            fb = sm.parse(bytes(ours.buf), sm.native_start(ours, have[mesh]), b.off + b.size, tps=False)
            for la, lb in zip(fa["lods"], fb["lods"]):
                for (_, va), (pos, vb) in zip(la["elements"], lb["elements"]):
                    if va[0] and not vb[0] and src.path(va[0]) in have:
                        struct.pack_into("<i", ours.buf, pos, have[src.path(va[0])])
                        done.append(f"{mesh}: {src.path(va[0])}")
    if done:
        with open(path, "wb") as fh:
            fh.write(bytes(ours.buf))
    return done


def mesh_audit(path, sources):
    """Copied BL2 StaticMeshes whose elements do not name the source's materials by path."""
    sys.path.insert(0, os.path.join(os.path.dirname(REPO), "borderlands2-claptastic-voyage-mod", "tools"))
    import cv_staticmesh as sm
    from cvpkg import Package
    ours = Package(path)
    have = {ours.path(x.index): x.index for x in ours.exports}
    bad = []
    for src_path, meshes in sources:
        src = Package(src_path)
        sidx = {src.path(x.index): x.index for x in src.exports}
        for mesh in meshes:
            a, b = src.exports[sidx[mesh] - 1], ours.exports[have[mesh] - 1]
            fa = sm.parse(bytes(src.buf), sm.native_start(src, sidx[mesh]), a.off + a.size, tps=False)
            fb = sm.parse(bytes(ours.buf), sm.native_start(ours, have[mesh]), b.off + b.size, tps=False)
            ea = [src.path(v[0]) if v[0] else None for la in fa["lods"] for _, v in la["elements"]]
            eb = [ours.path(v[0]) if v[0] else None for lb in fb["lods"] for _, v in lb["elements"]]
            if ea != eb:
                bad.append(f"{mesh}: source {ea}, ours {eb}")
    return bad


def mic_tail(pk, j):
    """(tail bytes, texture paths, static set as strings or None, offsets of its FName slots) of a cooked
    static-permutation MIC's native tail, read with pk's own tables: the texture list (count at +32 after the tags)
    and the FStaticParameterSet that ends the export (the CV port's cv_shadercache.static_key layout)."""
    size, off = pk.exports[j - 1][-2], pk.exports[j - 1][-1]
    end = wi._props_end(pk, off + 4, off + size)
    t = pk.t[end:off + size]
    n, = struct.unpack_from("<i", t, 32)
    tex = [pk.full_path(struct.unpack_from("<i", t, 36 + 4 * k)[0]) for k in range(n)]
    for p in range(len(t) - 32, 36 + 4 * n - 1, -1):
        q, key, slots, ok = p + 16, [t[p:p + 16]], [], True
        for extra in (24, 36, 21, 24):
            if q + 4 > len(t):
                ok = False
                break
            c, = struct.unpack_from("<i", t, q)
            q += 4
            if not 0 <= c <= 64 or q + c * (8 + extra) > len(t):
                ok = False
                break
            arr = []
            for _ in range(c):
                i, num = struct.unpack_from("<ii", t, q)
                if not 0 <= i < len(pk.names):
                    ok = False
                    break
                slots.append(q)
                arr.append((pk.names[i], num, t[q + 8:q + 8 + extra]))
                q += 8 + extra
            if not ok:
                break
            key.append(tuple(arr))
        if ok and q == len(t):
            return t, tex, tuple(key), slots
    return t, tex, None, []


def static_set_audit(path, source, paths):
    """Each copied MaterialInstanceConstant with a static permutation: its texture list and static parameter set,
    read with our tables, must equal the source's read with the source's, and its tail bytes may differ only in the
    set's FName slots (a TPS MIC tail left with TPS name indices is "Bad name index" at load: the cryo mod's
    Mat_Blood_Cubed_INST01, 2026-10-09)."""
    ours, src = Pkg(path), Pkg(source)
    bad = []
    for p in paths:
        j = src.find(p)
        if not j or not src.class_of(j).endswith("MaterialInstanceConstant"):
            continue
        if not wi.export_props(src, j).get("bHasStaticPermutationResource"):
            continue
        ta, xa, ka, slots = mic_tail(src, j)
        tb, xb, kb, _ = mic_tail(ours, ours.find(p))
        named = {s + k for s in slots for k in range(8)}
        diff = [k for k in range(min(len(ta), len(tb))) if ta[k] != tb[k] and k not in named]
        if ka is None or (xa, ka) != (xb, kb) or len(ta) != len(tb) or diff:
            bad.append(f"{p}: source {xa} {ka}, ours {xb} {kb}, other bytes changed at {diff[:8]}")
    return bad


def donor_texture_map(path, donor, roles):
    """--map pairs for upk_graft_tail: each texture in the donor tail's list that `roles` names."""
    import upk_graft_tail as gt
    p = gt.Package(path)
    d, dprops_end, dtail = gt.trailer(p, donor)
    count = struct.unpack_from("<i", dtail, 32)[0]
    pk = Pkg(path)
    pairs = []
    for k in range(count):
        ref = struct.unpack_from("<i", dtail, 36 + 4 * k)[0]
        tex = pk.full_path(ref)
        if tex in roles:
            pairs.append(f"{tex}={roles[tex]}")
    return pairs


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tps", default=TPS_DEFAULT)
    ap.add_argument("--bl2", default=BL2_DEFAULT)
    ap.add_argument("--install", action="store_true")
    args = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)
    for f in ("build.log", "copy_notes.txt"):
        if os.path.exists(os.path.join(WORK, f)):
            os.remove(os.path.join(WORK, f))

    gaige_src = os.path.join(args.bl2, GAIGE)
    if sha1(gaige_src) != GAIGE_SHA1:
        raise SystemExit(f"{gaige_src} is not the stock file (sha1 differs): restore it before building")
    gaige = wi.inflate(gaige_src, os.path.join(REPO, "work", "bl2", "GD_Tulip_Mechro_Streaming_SF.upk"))
    tps = wi.inflate(os.path.join(args.tps, STREAMING), os.path.join(REPO, "work", "tps", "GD_Enforcer_Streaming_SF.upk"))
    head = wi.inflate(os.path.join(args.tps, HEAD), os.path.join(REPO, "work", "tps", "CD_Enforcer_Head_Default_SF.upk"))
    step = lambda n, name: os.path.join(WORK, f"{n:02d}_{name}.upk")   # noqa: E731

    log("1. Gaige's streaming package, tables to EOF")
    tool("upk_relayout", gaige, step(1, "base"))

    log("1b. effects BL2 cooks into map packages (BL2's own copies; tools/wilhelm_fx.py)")
    fx_plan = wilhelm_fx.plan(tps, FX_ROOTS, args.bl2, BL2_FX_SOURCES, frozenset(SKIP_PATHS))
    cur = step(1, "base")
    tool("upk_add_import", cur, step(1, "fx_imports"), *(f"{p}|{c.rpartition('.')[0]}|{c.rpartition('.')[2]}"
                                                         for p, c in FX_IMPORTS))
    cur = step(1, "fx_imports")
    bl2_meshes = []
    for k, (fx_src, take) in enumerate(fx_plan[:-1]):
        copy(cur, fx_src, step(1, f"fx{k}_copy"), take, export_outers=True)   # never under Gaige's FX imports
        # a StaticMesh's native block names its BodySetup and element materials by the source's indices and holds an
        # absolute offset per LOD: re-pointed (unfixed, Saint's Probe_Shield_Mesh_Plane named export 5709 of TundraTrain
        # and the package load crashed, 2026-10-07). Parsed field by field (upk_convert_tps_staticmesh --bl2, the CV
        # parser): upk_fix_tps_mesh_copy's pattern search re-pointed vertex bytes equal to Mati_DigiPaneHexNoDot's
        # export number (0x1800) in Part_VehicleGibs' chunk meshes, which have one material each (2026-10-10)
        fx_pkg = Pkg(fx_src)
        meshes = [fx_pkg.full_path(j + 1) for j in range(len(fx_pkg.exports))
                  if fx_pkg.full_path(j + 1) in take and fx_pkg.class_of(j + 1).split(".")[-1] == "StaticMesh"]
        if meshes:
            tool("upk_convert_tps_staticmesh", step(1, f"fx{k}_copy"), fx_src, step(1, f"fx{k}_meshes"), *meshes, "--bl2")
            shutil.copyfile(step(1, f"fx{k}_meshes"), step(1, f"fx{k}_copy"))
            bl2_meshes.append((fx_src, meshes))
        tool("upk_relayout", step(1, f"fx{k}_copy"), step(1, f"fx{k}"))
        cur = step(1, f"fx{k}")
    fx_tps = fx_plan[-1][1]

    log("1c. his HUD action-skill art from TPS's Startup (tools/wilhelm_skills.py STARTUP_ROOTS)")
    import wilhelm_customs as wc
    tps_startup = wc.decompressed(wc.TPS_SOURCES["main"], "Startup")
    sp = tsp = Pkg(tps_startup)
    pre_startup = cur
    from_startup = [sp.full_path(j + 1) for j in range(len(sp.exports))
                    if any(sp.full_path(j + 1) == r or sp.full_path(j + 1).startswith(r + ".") for r in ws.STARTUP_ROOTS + DIALOG_STARTUP)]
    bl2_have = wilhelm_fx.bl2_startup_paths(args.bl2)
    startup_fx, need = wilhelm_fx.closure(sp, STARTUP_FX_ROOTS, bl2_have | set(from_startup))
    if need:
        raise SystemExit(f"TPS Startup effects reach objects neither file has: {need}")
    from_startup += [p for p in startup_fx if p not in from_startup]
    log(f"  {len(startup_fx)} effect exports under {list(STARTUP_FX_ROOTS)}")
    # what they name that BL2's Startup has (Mat_MuzzleFlashDistortion, Mati_Glow_Modulate_Angle_Fade ...): exports in
    # TPS's Startup, so the copier has no import to copy and nulled them; imported by path first, BL2's own objects
    shared = startup_bl2_refs(sp, startup_fx, bl2_have, args.bl2)
    # his class mods (COM_STARTUP): what they name of BL2's (by path, or under COM_REMAP's BL2 name) imported first, and
    # BL2's class-mod master for the power core's mesh slot
    com = [sp.full_path(j + 1) for j in range(len(sp.exports))
           if any(sp.full_path(j + 1) == r or sp.full_path(j + 1).startswith(r + ".") for r in COM_STARTUP)]
    from_startup += [p for p in com if p not in from_startup]
    log(f"  {len(com)} class-mod exports under {len(COM_STARTUP)} roots")
    have_shared = {p for p, _ in shared}
    shared += [x for x in startup_bl2_refs(sp, com, bl2_have, args.bl2, COM_REMAP) + [COM_MASTER]
               if x[0] not in have_shared and not have_shared.add(x[0])]
    if shared:
        tool("upk_add_import", cur, step(1, "tps_startup_imports"), *(f"{p}|{c.split('.')[0]}|{c.split('.')[-1]}"
                                                                        for p, c in shared))
        cur = step(1, "tps_startup_imports")
        log(f"  BL2 Startup objects they name, imported: {[p for p, _ in shared]}")
    copy(cur, tps_startup, step(1, "tps_startup_copy"), from_startup, export_outers=True, import_remap=COM_REMAP)
    tool("upk_relayout", step(1, "tps_startup_copy"), step(1, "tps_startup"))
    cur = step(1, "tps_startup")

    log("2. Wilhelm's pawn, body, meshes, animations from GD_Enforcer_Streaming_SF; Wolf's own effects")
    src = Pkg(tps)
    targets, skipped = copy_targets(src)
    log(f"  {len(targets)} exports under {len(ROOTS)} roots; not copied (TPS-only class): {skipped}; "
        f"{len(fx_tps)} effect exports")
    targets += [p for p in fx_tps if p not in targets]
    # his sound events (tools/wilhelm_audio.py ships their banks, GD_Wilhelm_SF_SFX / _Voice): every AkEvent of the
    # file, so his graphs, anim notifies, Wolf and Saint link to them instead of None
    ak = [src.full_path(j) for j in range(1, len(src.exports) + 1) if src.class_of(j) == "Engine.AkEvent"]
    targets += [p for p in ak if p not in targets]
    log(f"  {len(ak)} sound events")
    copy(cur, tps, step(2, "streaming"), targets, RENAMES, aliases={ws.TPS_ACTION_SKILL: ws.ACTION_SKILL})
    # TPS StaticMeshes copied from his TPS file (FX_CO_Prototype.Mesh.SM_FX_ScreenMask, the Overcharged screen):
    # verbatim they keep TPS's native layout and absolute offsets (the Lawbringer mod's Crackdown_Mesh died in a memcpy
    # at load); converted with the CV converter as the Lawbringer gate does (upk_convert_tps_staticmesh.py)
    tps_meshes = [p for p in targets if src.find(p) and src.class_of(src.find(p)).split(".")[-1] == "StaticMesh"]
    if tps_meshes:
        tool("upk_convert_tps_staticmesh", step(2, "streaming"), tps, step(2, "streaming_meshes"), *tps_meshes)
        shutil.copyfile(step(2, "streaming_meshes"), step(2, "streaming"))
        log(f"  TPS mesh layout -> BL2's: {tps_meshes}")
    # BL2-sourced meshes (step 1b) whose element material the map package imports from elsewhere came through None;
    # those TPS's file has were copied just now (FX_ROOTS): pointed at our copy
    filled = fill_mesh_elements(step(2, "streaming"), bl2_meshes)
    if filled:
        log(f"  mesh element materials resolved after the TPS copy: {filled}")

    log("3. his default head from CD_Enforcer_Head_Default_SF")
    tool("upk_relayout", step(2, "streaming"), step(2, "streaming_eof"))       # the copier appends after the tables
    copy(step(2, "streaming_eof"), head, step(3, "head_copy"), list(HEAD_PATHS))
    tool("upk_relayout", step(3, "head_copy"), step(3, "head"))

    log("4. skeletal meshes: bone names, material lists, bulk offsets")
    cur = step(4, "meshes")
    shutil.copyfile(step(3, "head"), cur)
    ours = Pkg(cur)
    meshes = [p for p in targets if src.class_of(src.find(p)).split(".")[-1] == "SkeletalMesh"]
    meshes += [p for p in HEAD_PATHS if p.startswith("CD_Heads_")]
    for mpath in meshes:
        source = head if mpath in HEAD_PATHS else tps
        mats = MESH_MATERIALS.get(mpath) or skelmesh_material_paths(source, mpath)
        tool("upk_fix_skelmesh_copy", cur, source, mpath, "--materials=" + ",".join(mats))
        log(f"  {mpath}: materials {mats}")
    # the class mods' power core (TPS Startup): its slots named TPS's material instances, which are not copied; BL2's
    # class-mod master stands in (every definition draws its runtime instance of it through OverrideMaterial)
    com_mats = [COM_MASTER[0]] * len(skelmesh_material_paths(tps_startup, COM_MESH))
    tool("upk_fix_skelmesh_copy", cur, tps_startup, COM_MESH, "--materials=" + ",".join(com_mats))
    log(f"  {COM_MESH}: materials {com_mats}")

    log("5. names and imports for the in-place steps")
    ensure_names_and_imports(cur, ("Child2Weight", "Child2WeightTarget", "FloatProperty", "Weight"),
                             (("Core", "Class", "Engine", "AnimNodeBlend"),))

    log("6. AimOffset profile names, behavior provider tails, the pawn's on-demand marker")
    tool("upk_fix_aimoffset_names", tps, cur, step(6, "aimoffset"), "GD_Enforcer_Streaming.Character")
    # the variable records name things Gaige's name table lacks (Wolf's graphs: ActionSkill, MySupportDrone, Owner,
    # Self); the tool lists them and stops, so they are added and the step rerun
    out = tool("upk_fix_bpd_tails", step(6, "aimoffset"), tps, step(7, "bpdtails"), check=False)
    if "names our file lacks:" in out:
        import ast
        missing = ast.literal_eval(out.split("names our file lacks:", 1)[1].splitlines()[0].strip())
        tool("upk_relayout", step(6, "aimoffset"), step(6, "aimoffset_eof"))
        tool("upk_add_names", step(6, "aimoffset_eof"), step(6, "aimoffset_names"), *missing)
        tool("upk_relayout", step(6, "aimoffset_names"), step(6, "aimoffset_names_eof"))
        log(f"  names added for the behavior provider tails: {missing}")
        tool("upk_fix_bpd_tails", step(6, "aimoffset_names_eof"), tps, step(7, "bpdtails"))
    elif not os.path.exists(step(7, "bpdtails")):
        raise SystemExit("upk_fix_bpd_tails failed:\n" + out[-3000:])
    # the same for the providers copied from TPS's Startup (step 1c: the class mods' graphs, the Legendary Enforcer's
    # equip / unequip pair); the tool only touches providers whose path the given source has
    if os.path.exists(step(7, "bpdtails_startup")):
        os.remove(step(7, "bpdtails_startup"))         # a stale one would pass the existence check below
    out = tool("upk_fix_bpd_tails", step(7, "bpdtails"), tps_startup, step(7, "bpdtails_startup"), check=False)
    if "names our file lacks:" in out and "names our file lacks: []" not in out:
        import ast
        missing = ast.literal_eval(out.split("names our file lacks:", 1)[1].splitlines()[0].strip())
        tool("upk_relayout", step(7, "bpdtails"), step(7, "bpdtails_eof"))
        tool("upk_add_names", step(7, "bpdtails_eof"), step(7, "bpdtails_names"), *missing)
        tool("upk_relayout", step(7, "bpdtails_names"), step(7, "bpdtails_names_eof"))
        log(f"  names added for the TPS Startup providers' tails: {missing}")
        tool("upk_fix_bpd_tails", step(7, "bpdtails_names_eof"), tps_startup, step(7, "bpdtails_startup"))
    elif not os.path.exists(step(7, "bpdtails_startup")):
        raise SystemExit("upk_fix_bpd_tails (TPS Startup) failed:\n" + out[-3000:])
    log("  " + (out.strip().splitlines() or ["(no output)"])[-1])
    tool("upk_set_tag", step(7, "bpdtails_startup"), step(8, "marker"), MARKER[0], "LinkedOnDemandPackage", MARKER[2])

    log("7. TPS anim-tree condition nodes -> AnimNodeBlend; emptied arrays; stale class imports")
    retype_optimize_nodes(step(8, "marker"), step(9, "animnodes_retyped"))
    tool("upk_relayout", step(9, "animnodes_retyped"), step(9, "posture_eof"))
    tool("upk_add_import", step(9, "posture_eof"), step(9, "posture_import"), "Engine.AnimNodeBlendList|Core|Class")
    retype_posture_nodes(step(9, "posture_import"), step(9, "posture_retyped"))
    cur = step(9, "posture_retyped")
    for k, (export, tag) in enumerate(EMPTY_ARRAYS):
        out = step(9, f"empty{k}")
        tool("upk_truncate_array", cur, out, export, tag, 0)
        log(f"  {export}.{tag} emptied")
        cur = out
    for k, (export, tag, keep) in enumerate(ws.TRUNCATE):
        out = step(9, f"trunc{k}")
        tool("upk_truncate_array", cur, out, export, tag, keep)
        log(f"  {export}.{tag} cut to {keep}")
        cur = out
    neutralize = NEUTRALIZE + tuple(ws.tps_only(src)) + ws.SAINT_SPAWNER_STUBS + (ws.GAIGE_POP_SPAWN, ws.WOLF_SPAWN_NODE)
    if neutralize:
        out = step(9, "neutralized")
        tool("upk_neutralize", cur, out, "--retype=WillowGame.Behavior_DebugMessage", "--exact", *neutralize)
        log(f"  retyped to Behavior_DebugMessage, emptied: {list(neutralize)}")
        cur = out
    # Wolf's idle patrol: his AI tree's N12 (Patrol_250) runs only "If Flag_IsFlightModeFlying", a flag TPS computes by
    # FunctionName (WillowMind.IsFlightModeFlying) and BL2's resolver cannot (no FunctionName path, no such function):
    # it always read false, so he only followed and hovered (tps_re_wolf.md Q1 rule 3; user, 2026-10-06). His class
    # flies from the start (FlightMode_Flying in both games), so the gate is lifted, as Leon's port does.
    out = step(9, "wolf_patrol_gate")
    tool("upk_set_tag", cur, out, "GD_Cork_PersonalAssistant.AI.WillowAIDef_PersonalAssistant", "NodeList[12].CanRunIf",
         "None")
    cur = out
    overwrite_stale_imports(cur, step(9, "animnodes"))

    log("8. textures inline, byte-exact from TPS")
    tfc_dir = os.path.join(args.tps, "WillowGame", "CookedPCConsole")
    ours = Pkg(step(9, "animnodes"))
    body_tex = [ours.full_path(j + 1) for j in range(len(ours.exports))
                if ours.class_of(j + 1).split(".")[-1] == "Texture2D"
                and ours.full_path(j + 1).startswith(("Char_Co_Enforcer", "Weap_Co_WilhelmDrone"))
                and ours.full_path(j + 1) not in HEAD_PATHS]
    tool("upk_reinline_from_tps", step(9, "animnodes"), step(10, "bodytex"), tps, tfc_dir, *[f"{p}={p}" for p in body_tex])
    head_tex = [p for p in HEAD_PATHS if ".Textures." in p]
    tool("upk_reinline_from_tps", step(10, "bodytex"), step(11, "headtex"), head, tfc_dir, *[f"{p}={p}" for p in head_tex])
    log(f"  inlined {body_tex + head_tex}")
    # effect textures: TPS's from TPS, BL2's from the map package they came from and BL2's own .tfc files (a copy
    # renamed under WilhelmCopy_ must never stream: memory "shadow copies of streamed textures")
    cur = step(11, "headtex")
    bl2_tfc = os.path.join(args.bl2, "WillowGame", "CookedPCConsole")
    for k, (fx_src, take) in enumerate(fx_plan):
        sp = Pkg(fx_src)
        tex = [p for p in take if sp.class_of(sp.find(p)).split(".")[-1] == "Texture2D"]
        if not tex:
            continue
        out = step(11, f"fxtex{k}")
        tool("upk_reinline_from_tps", cur, out, fx_src, tfc_dir if fx_src == tps else bl2_tfc, *[f"{p}={p}" for p in tex])
        log(f"  inlined from {os.path.basename(fx_src)}: {tex}")
        cur = out
    out = step(11, "aatex")
    tool("upk_reinline_from_tps", cur, out, tps, tfc_dir, f"{ws.AA_TPS_TEXTURE}={ws.AA_TPS_TEXTURE}")
    tool("upk_reinline_from_tps", out, step(11, "hudaatex"), tps_startup, tfc_dir, f"{ws.HUD_AA_TEXTURE}={ws.HUD_AA_TEXTURE}")
    cur = step(11, "hudaatex")
    log(f"  inlined {ws.AA_TPS_TEXTURE} (TPS streaming), {ws.HUD_AA_TEXTURE} (TPS Startup)")
    startup_tex = [p for p in startup_fx if tsp.class_of(tsp.find(p)).split(".")[-1] == "Texture2D"]
    startup_tex += list(COM_TEXTURES)              # the power core's (TPS's CharTextures / Textures caches)
    if startup_tex:
        tool("upk_reinline_from_tps", cur, step(11, "startupfxtex"), tps_startup, tfc_dir, *[f"{p}={p}" for p in startup_tex])
        cur = step(11, "startupfxtex")
        log(f"  inlined from TPS Startup: {startup_tex}")
    fx_tail = cur

    log("9. BL2-compiled permutation tails on the material instances")
    cur = fx_tail
    ours = Pkg(cur)
    have = {ours.full_path(j + 1) for j in range(len(ours.exports))}
    n = 12
    for mic, roles in MICS.items():
        if mic not in have:
            log(f"  {mic}: not in the package, skipped")
            continue
        pairs = donor_texture_map(cur, MIC_DONOR, roles)
        out = step(n, "mic")
        tool("upk_graft_tail", cur, out, mic, MIC_DONOR, *(["--map=" + ",".join(pairs)] if pairs else []))
        log(f"  {mic} <- {MIC_DONOR} tail; textures {pairs}")
        cur, n = out, n + 1

    log("9b. his skill tree: Wolf on the action skill's factory, branch names, icons (tools/wilhelm_skills.py)")
    tool("upk_relayout", cur, step(30, "tree_eof"))
    skill_icons(step(30, "tree_eof"), step(31, "tree_icons"), Pkg(tps))
    tool("upk_set_tag", step(31, "tree_icons"), step(32, "tree_factory_pre"), ws.ACTION_FACTORY, "PawnBalanceDefinition",
         ws.WOLF_BALANCE)
    tool("upk_set_tag", step(32, "tree_factory_pre"), step(32, "tree_factory"), ws.ACTION_SKILL, "SkillIcon",
         ws.AA_TPS_MOVIE)
    tool("upk_set_tag", step(32, "tree_factory"), step(32, "duration"), ws.ACTION_SKILL, "InitialDuration",
         str(ws.ACTION_DURATION))
    tool("upk_set_tag", step(32, "duration"), step(32, "cooldown"),
         ws.COOLDOWN_ATTRIBUTE + ".ConstantAttributeValueResolver_0", "ConstantValue", str(ws.ACTION_COOLDOWN))
    tool("upk_set_tag", step(32, "cooldown"), step(32, "summon_move"), ws.SUMMON_MOVE_BEHAVIOR, "SpecialMove",
         ws.SUMMON_MOVE)
    cur = step(32, "summon_move")
    for k, (branch, name) in enumerate(ws.BRANCH_NAMES.items()):
        tool("upk_set_str", cur, step(33 + k, "branch"), branch, "BranchName", name)
        cur = step(33 + k, "branch")
    for k, (prop, text) in enumerate((("SkillName", ws.ACTION_NAME), ("SkillDescription", ws.ACTION_DESCRIPTION))):
        tool("upk_set_str", cur, step(36 + k, "action"), ws.ACTION_SKILL, prop, text)
        cur = step(36 + k, "action")
    tp = Pkg(tps)
    marked = [p for p in ws.skills(tp)
              if any(old in (wi.export_props(tp, tp.find(p)).get("SkillDescription") or "") for old, _ in ws.MARKUP)]
    n = 40
    for skill in marked:
        for old, new in ws.MARKUP:
            tool("upk_set_str", cur, step(n, "markup"), skill, "SkillDescription", "--sub", old, new)
            cur, n = step(n, "markup"), n + 1
    log(f"  TPS markup -> BL2's in {marked}")
    log(f"  action skill factory -> {ws.WOLF_BALANCE}; branch names {list(ws.BRANCH_NAMES.values())}")

    log("9c. Saint mounted on his pawn (tools/wilhelm_skills.py)")
    tool("upk_set_tag", cur, step(50, "saint_tree"), ws.SAINT_MESH, "AnimTreeTemplate", ws.SAINT_TREE)
    cur = step(50, "saint_tree")
    for k, n in enumerate(ws.MENU_ONLY_ATTACHMENTS):
        att = f"BodyComposition.Attachments[{n}].SwitchIdentifier"
        tool("upk_set_tag", cur, step(51 + k, "saint_switch"), ws.BODY_CLASS, att, 2)
        cur = step(51 + k, "saint_switch")
    set_vector(cur, step(57, "saint_offset"), ws.SAINT_MESH, "Translation", ws.SAINT_OFFSET)
    cur = step(57, "saint_offset")
    tool("upk_set_tag", cur, step(58, "heal_constraint"), ws.HEAL_SKILL, "SkillConstraints[0].Evaluator", ws.HEAL_CONSTRAINT)
    tool("upk_truncate_array", step(58, "heal_constraint"), step(59, "heal_constraints"), ws.HEAL_SKILL, "SkillConstraints", 1)
    cur = step(59, "heal_constraints")
    log(f"  {ws.SAINT_MESH}: {ws.SAINT_TREE}, offset {ws.SAINT_OFFSET}; attachments {ws.MENU_ONLY_ATTACHMENTS} off "
        f"{ws.SAINT_SWITCH}")

    log("9c2. Overcharge's sprite material on the additive master (black squares on the translucent one)")
    # MI_FX_Overcharge (TPS) sets only a DXT1 (no alpha) Emissive_GP on BL2's translucent Mat_Basic_FX_Unlit_Tran_MS:
    # every Overcharged sprite drew as an opaque black quad (2026-10-08; reparenting at runtime kept the compiled
    # permutation). Its sibling MI_FX_Bolt draws the same kind of texture on the additive master: its parent and
    # compiled tail (its texture list mapped to Overcharge's texture) go to MI_FX_Overcharge.
    oc, bolt = "FX_CO_Enforcer.Materials.MI_FX_Overcharge", "FX_CO_Enforcer.Materials.MI_FX_Bolt"
    tool("upk_relayout", cur, step(59, "oc_eof"))
    tool("upk_set_tag", step(59, "oc_eof"), step(59, "oc_parent"), oc, "Parent",
         "FX_Shared_MasterShaders.Materials.Additive.Mat_FX_Unlit_Add_MS")
    tool("upk_graft_tail", step(59, "oc_parent"), step(59, "oc_tail"), oc, bolt,
         "--map=FX_CO_Enforcer.Textures.T_FX_Overcharge02_E=FX_CO_Enforcer.Textures.T_FX_Overcharge_E")
    cur = step(59, "oc_tail")

    log("9d. the throw-out: spawner projectiles' mesh (BL2's) (tools/wilhelm_skills.py)")
    tool("upk_relayout", cur, step(60, "throw_eof"))
    tool("upk_add_import", step(60, "throw_eof"), step(61, "throw_import"), f"{ws.SPAWNER_MESH}|Engine|StaticMesh")
    cur = step(61, "throw_import")
    for k, comp in enumerate(ws.SPAWNER_MESH_COMPONENTS):
        tool("upk_set_tag", cur, step(62 + k, "throw_mesh"), comp, "StaticMesh", ws.SPAWNER_MESH)
        cur = step(62 + k, "throw_mesh")
    tool("upk_relayout", cur, step(66, "unarmed_eof"))
    tool("upk_append_array", step(66, "unarmed_eof"), step(67, "unarmed_seq"), "Anim_1st_Person.1st_Person_Unarmed",
         "Sequences", "Anim_1st_Person.1st_Person_Unarmed.Melee_Unarmed")
    cur = step(67, "unarmed_seq")
    # his 1st-person melee: TPS's third entry (Melee_Unarmed, under a TPS-only OzInstanceDataExpressionEvaluator "no
    # weapon" check, stripped by SKIP_CLASSES) was left unconditioned, playing an anim his arms lack; the armed
    # 'Melee' entry before it is TPS's punch
    tool("upk_truncate_array", cur, step(65, "melee1st"), "GD_Enforcer_Streaming.WeaponHolds1st.WeaponHold1st_Enforcer_Default",
         "WeaponActions[0].Actions[0].Animations", 2)
    cur = step(65, "melee1st")
    # (Wolf's spawner's own population node is stubbed: Mods/Enforcer/throw.py spawns him at the burst, saved as
    # 'DeathTrap')

    log("10. tables to EOF")
    final = os.path.join(WORK, OUT_NAME)
    tool("upk_relayout", cur, final)

    log("11. audits -> audit.txt")
    with open(os.path.join(WORK, "audit.txt"), "w", encoding="utf-8") as fh:
        def tops(take):
            """the copied objects whose outer was not copied with them (prefixes for the audits)"""
            s = set(take)
            return [p for p in take if p.rpartition(".")[0] not in s]
        fx_checks = tuple(("upk_verify_copy", (final, p, "--prefix=" + ",".join(tops(t)))) for p, t in fx_plan[:-1])
        fx_checks += (("upk_verify_copy", (final, tps_startup, "--prefix=" + ",".join(tops(startup_fx)))),
                      # the class mods; the audit remaps every path under a renamed head, our own copies under
                      # GD_Cork_ItemGrades / _Itempools included, so only GD_Cork_ClassMods is given: the one BAD left
                      # is BalDef_ClassMod_Enforcer.BaseDefinition, which is BL2's GD_ItemGrades...AllParts by design
                      ("upk_verify_copy", (final, tps_startup, "--remap-imports=GD_Cork_ClassMods=GD_ClassMods",
                                           "--prefix=" + ",".join(tops(com)))),
                      ("upk_check_tails", (final, tps_startup, pre_startup)))
        for name, a in (("upk_verify_copy", (final, tps, "--prefix=" + ",".join(r for r in ROOTS if r not in RENAMES))),
                        ("upk_verify_copy", (final, tps, "--prefix=" + ",".join(tops(fx_tps)))),
                        *fx_checks,
                        ("upk_verify_copy", (final, head, "--prefix=CD_Heads_Enforcer_MainGame.Skel_Enf000,Char_Co_Enforcer.Material.Mati_Enforcer_Head")),
                        ("upk_check_tails", (final, tps, step(1, "base"))),
                        ("upk_check_imports", (final,)),
                        ("upk_check_imports", (step(1, "base"),)),
                        ("upk_check_names", (final,))):
            fh.write(f"==== {name} {' '.join(os.path.basename(str(x)) for x in a)}\n")
            fh.write(tool(name, *a, check=False))
        bad = parse_audit(final, tuple(ROOTS) + tuple(RENAMES.values()) + HEAD_PATHS
                          + tuple(p for _, t in fx_plan for p in t) + tuple(startup_fx) + tuple(com))
        fh.write(f"==== tagged blocks of the copied exports: {len(bad)} that do not parse\n")
        fh.writelines(b + "\n" for b in bad)
        twins = export_import_twins(final)
        fh.write(f"==== paths both an export and an import (references to the import resolve to None): {len(twins)}\n")
        fh.writelines(t + "\n" for t in twins)
        bad += twins
        ints = int_array_audit(final, tps, tuple(r for r in ROOTS if r not in RENAMES) + tuple(fx_tps))
        for fx_src, take in fx_plan[:-1]:
            ints += int_array_audit(final, fx_src, tuple(take))
        ints += int_array_audit(final, tps_startup, tuple(startup_fx) + tuple(com))
        fh.write(f"==== small-int arrays changed by the copy (ints taken for objects): {len(ints)}\n")
        fh.writelines(b + "\n" for b in ints)
        bad += ints
        mics = static_set_audit(final, tps_startup, startup_fx)
        fh.write(f"==== TPS Startup material instances whose native tail (texture list, static set) differs from the "
                 f"source's once read with each file's tables: {len(mics)}\n")
        fh.writelines(b + "\n" for b in mics)
        bad += mics
        meshes = mesh_audit(final, bl2_meshes)
        fh.write(f"==== BL2-sourced static meshes whose element materials differ from the source's by path: "
                 f"{len(meshes)}\n")
        fh.writelines(b + "\n" for b in meshes)
        bad += meshes
    if bad:
        raise SystemExit(f"{len(bad)} copied exports do not parse (audit.txt); not installing")
    size = os.path.getsize(final)
    log(f"wrote {final} ({size / 1e6:.1f} MB)")

    if args.install:
        # never write over the copy a running game has open (the Zane port's rule)
        running = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Borderlands2.exe"], capture_output=True, text=True).stdout
        if "Borderlands2.exe" in running:
            raise SystemExit("Borderlands 2 is running: close it, then install")
        import install                                  # the mod's MO2 folder (2026-10-08); --bl2 is only read
        dst_dir = os.path.join(install.GAME, INSTALL_DIR)
        os.makedirs(dst_dir, exist_ok=True)
        shutil.copyfile(final, os.path.join(dst_dir, OUT_NAME))
        log(f"installed {os.path.join(dst_dir, OUT_NAME)}")


if __name__ == "__main__":
    main()
