"""
Wilhelm's skill tree as BL2 shows it (the visible part of the skills port; the skills' own behaviour is gate 4).

Shared by tools/wilhelm_gate.py (copies the tree) and tools/wilhelm_ui.py (builds the icons):

- TPS's SkillTree_Enforcer, its four branches and three layouts and the 33 pickable skills with their helper skills
  (`_Active`, `_Feedback` ...) are copied as they are. The root branch's action skill, TPS's Skill_AirPower, is a
  PersonalAssistActionSkill (TPS-only): the copy points at our copy of Gaige's Skill_DeathTrap instead (ACTION_SKILL, a
  SkillDefinition whose ActionSkillArchetype is the ActionSkill_DeathTrap actor; the actor itself in a tree slot
  crashed at load, "Failed to find function DoesSkillPassMinGradeTest": BL2's ActionSkill is an Actor, not a
  SkillDefinition). The gate gives it TPS's Skill_AirPower name, text and icon and sets the actor's spawn factory on
  Wolf's balance.
- Icons: BL2's SkillDefinition plays the SwfMovie in SkillIcon and has no SkillIconTextureName (TPS's shared movie
  places none of its images: blank icons, the Jack mod's v30). Each TPS icon name gets its own movie in GD_Wilhelm_UI
  (UI_Wilhelm.<icon name>), made from one of Gaige's single-icon movies with TPS's pixels, and every skill naming
  that icon points at it.
- Branch names upper-cased, as BL2 shows every character's (the Jack mod's v31).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "upktools"))
import wilhelm_inventory as wi                      # noqa: E402

ROOTS = ("GD_Enforcer_Streaming.SkillTree",          # SkillTree_Enforcer (the class's SkillTreePath)
         "GD_Enforcer_Skills.SkillTree",              # the four branches and three layouts
         "GD_Enforcer_Skills.HunterKiller",
         "GD_Enforcer_Skills.CyberCommando",
         "GD_Enforcer_Skills.Dreadnought",
         "GD_Enforcer_Skills.Misc")                  # the skills' attributes and inits (BL2 classes only)
TREE = "GD_Enforcer_Streaming.SkillTree.SkillTree_Enforcer"
# Saint, mounted on Wilhelm (decided 2026-10-04: TPS's OzSupportDrone glides between follow sockets with native code
# BL2 lacks). TPS's own main-menu Saint, SkeletalMeshComponent_174 of his pawn, shows when his body composition's
# IsInMainMenu switch is 1 (BL2 never sets it): Mods/Enforcer/saint.py sets it while Wolf is out. The menu Wolf and the
# four re-rez particles on the same switch move to a value nothing sets; Saint gets TPS's AnimTree_SupportDrone (BL2
# classes; it blends his Support_F/B/L/R by the owner's velocity) and the first follow socket's offset.
SAINT_ROOTS = ("GD_SupportDrone.Anims", "GD_Enforcer_Skills.ActionSkill.Skill_SupportDroneHealthRegen")
SAINT_MESH = "GD_Enforcer_Streaming.Pawn_Enforcer.SkeletalMeshComponent_174"
SAINT_TREE = "GD_SupportDrone.Anims.AnimTree_SupportDrone"
SAINT_OFFSET = (13.829147338867188, -150.2368621826172, 92.0)      # SocketComponent_226 (SupportDrone_Socket_1)
SAINT_SWITCH = "IsInMainMenu"
BODY_CLASS = "GD_Enforcer_Streaming.BodyClass_Enforcer"
MENU_ONLY_ATTACHMENTS = (45, 46, 47, 48, 49)       # SkeletalMeshComponent_173 (menu Wolf), ParticleSystemComponent_80..83
TPS_ACTION_SKILL = "GD_Enforcer_Skills.ActionSkill.Skill_AirPower"
# our copy of Gaige's action skill, by its path in the gate file (tools/wilhelm_package.py moves it under WilhelmCopy_)
ACTION_SKILL = "GD_Tulip_Mechromancer_Skills.Action.Skill_DeathTrap"
# TPS's timing (Skill_AirPower: SkillDuration +35, Auxillary Tanks +2 a grade; Startup Cooldown_Drone 42; tps_re_skills
# section 1). Our copy of Gaige's skill had her 60 / 60. The cooldown constant feeds his own cooldown pool
# (Mods/Enforcer/character.apply_cooldown; the class otherwise shares Gaige's Pool_DeathTrapCoolDown).
ACTION_DURATION = 35.0
ACTION_COOLDOWN = 42.0
COOLDOWN_ATTRIBUTE = "GD_Tulip_Mechromancer_Skills.Action.Cooldown_DeathTrap"
# the summon's special move: Gaige's SpecialMove_SummonDeathtrap_Master plays "Summon_Robot", which his AnimSets lack
# (no throw); TPS's OnWolfActivate plays Anim_ThrowDrones ("Throw_Drones", 1st person "Throw_Turret")
SUMMON_MOVE_BEHAVIOR = "GD_Tulip_Mechromancer_Skills.Action.ActionSkill_DeathTrap.BehaviorProviderDefinition_15.Behavior_SpecialMove_10"
SUMMON_MOVE = "GD_Enforcer_Streaming.Anims.Anim_ThrowDrones"
# TPS's throw-out (research 2026-10-07): at +0.10 s two spawner projectiles leave him, 19 degrees left (Wolf) and right
# (Saint) of his aim; ~0.3 s later each bursts (Digistruct_Completed_Part) and its drone appears there. Ours: the
# projectiles are copied and fired by Mods/Enforcer/throw.py; Gaige's immediate population spawn is stubbed; Wolf's
# spawner saves him as 'DeathTrap' so Gaige's pet slot still binds him (DeathtrapActionSkill.SetInstanceData);
# Saint's spawner's TPS-only interactive-object spawn is stubbed and Python spawns Saint at its burst.
WOLF_SPAWNER = "GD_Enforcer_Skills.Projectiles.Projectile_WolfSpawner"
SAINT_SPAWNER = "GD_Enforcer_Skills.Projectiles.Projectile_SaintSpawner"
SPAWNER_MESH_COMPONENTS = (WOLF_SPAWNER + ".StaticMeshComponent_2140", SAINT_SPAWNER + ".StaticMeshComponent_3462")
SPAWNER_MESH = "FX_WEP_Shared.Meshes.RL_Rocket_Child"      # BL2 Startup (TPS's RL_Rocket_Child_V2 is TPS-only)
WOLF_SPAWN_NODE = WOLF_SPAWNER + ".BehaviorProviderDefinition_1.Behavior_SpawnFromPopulationSystem_3"
# stubbed too: its graph places Wolf ~29,000 u off in BL2 (the offset math); throw.py spawns him at the burst with the
# node's own factory (kept: a stubbed node keeps its child objects)
_SAINT_BPD = SAINT_SPAWNER + ".BehaviorProviderDefinition_1."
SAINT_SPAWNER_STUBS = (_SAINT_BPD + "Behavior_SpawnFromPopulationSystem_25",
                       _SAINT_BPD + "Behavior_AddInstanceDataFromBehaviorContext_276",
                       _SAINT_BPD + "Behavior_AddInstanceDataFromBehaviorContext_277",
                       _SAINT_BPD + "Behavior_FollowAllegiance_25",
                       _SAINT_BPD + "Behavior_SpawnParticleSystem_426")
GAIGE_POP_SPAWN = ("GD_Tulip_Mechromancer_Skills.Action.ActionSkill_DeathTrap.BehaviorProviderDefinition_15."
                   "Behavior_SpawnFromPopulationSystem_8")
ACTION_FACTORY = ("GD_Tulip_Mechromancer_Skills.Action.ActionSkill_DeathTrap.BehaviorProviderDefinition_15."
                  "Behavior_SpawnFromPopulationSystem_8.PopulationFactoryBalancedAIPawn_0")
ACTION_NAME = "Wolf and Saint"
ACTION_DESCRIPTION = (
    "[skill]Action Skill[-skill]. Press <StringAliasMap:Action.ActionSkill> to summon [skill]Wolf[-skill] and "
    "[skill]Saint[-skill], your trusty combat drones. [skill]Wolf[-skill] will roam and attack enemies, while "
    "[skill]Saint[-skill] will stay close to you and replenish your [skill]Health[-skill]. [skill]Saint[-skill] has a "
    "protective shield, but [skill]Wolf[-skill] can be damaged by enemies. Press and hold "
    "<StringAliasMap:Action.ActionSkill> to recall [skill]Wolf[-skill] and [skill]Saint[-skill] and have some of your "
    "[skill]Cooldown[-skill] refunded.")
WOLF_BALANCE = "GD_Balance_SkillActors.PersonalAssistant.Pawn_Balance_PersonalAssistant"
BRANCH_NAMES = {"GD_Enforcer_Skills.SkillTree.Branch_HunterKiller": "HUNTER-KILLER",
                "GD_Enforcer_Skills.SkillTree.Branch_CyberCommando": "CYBER COMMANDO",
                "GD_Enforcer_Skills.SkillTree.Branch_Dreadnought": "DREADNOUGHT"}
# TPS-only behaviours in the copied graphs: retyped to Behavior_DebugMessage stubs (Vengeance Cannon's weapon slot,
# Hazmat Containment's spread, Wilhelm 2.0's voice filter); gate 4 replaces them
TPS_ONLY_CLASSES = ("WillowGame.Behavior_ClearWeaponSlot", "WillowGame.Behavior_SpawnWeaponAndEquip",
                    "WillowGame.Behavior_UnequipWeaponSlot", "WillowGame.OzBehavior_ForceSpreadStatusEffect",
                    "WillowGame.OzBehavior_GetRandomEnemyInRange", "WillowGame.OzBehavior_HasPlayerFlag",
                    "WillowGame.OzBehavior_SetPlayerFlag", "WillowGame.OzBehavior_SetPlayerVoiceFilter")
# TPS added SDE_DamagedByUnknown to ESkillDamageEvents (BL2 has DamagedByEnemy / DamagedByFriendly / ...): it is the
# last of these skills' three DamageEvents, so the arrays keep BL2's two (enum_audit flagged it, 2026-10-04)
TRUNCATE = (("GD_Enforcer_Skills.CyberCommando.DivertPower", "DamageEvents", 2),
            ("GD_Enforcer_Skills.CyberCommando.VengeanceCannon", "DamageEvents", 2))
# TPS's text markup BL2's skill cards lack -> BL2's (Power Fist's "[useful]Cyborg Augmentation:[-useful]" showed raw)
MARKUP = (("[useful]", "[skill]"), ("[-useful]", "[-skill]"))
# Saint's healing skill: its first constraint's HealthStateExpressionEvaluator_1 sets only TPS's bUsePercentage /
# HealthPercentage, which BL2's evaluator lacks (it has bDead / bInjured / bHealthy): no flag set, always false, the
# skill stayed paused ("activate returned True, active True", no healing, 2026-10-04). Constraint 0 is pointed at the
# other evaluator (bHealthy: no regeneration while down) and the array cut to that one.
HEAL_SKILL = "GD_Enforcer_Skills.ActionSkill.Skill_SupportDroneHealthRegen"
HEAL_CONSTRAINT = HEAL_SKILL + ".HealthStateExpressionEvaluator_0"
# the action skill's art, TPS's own, as the Jack and Nisha mods ship theirs (user, 2026-10-07: "look at how jack and nisha
# do it and copy"): the skill screen plays TPS's movie and 212x72 image unchanged (a Gaige movie with his art squeezed in
# never sat right), and the HUD uses TPS's UI_HUD_AAIcons.AA-Wilhelm from TPS's Startup (Gaige's Deathtrap icon showed)
AA_TPS_MOVIE = "SharedSkillIcons_Wilhelm.AAIcon-WilhelmAA"
AA_TPS_TEXTURE = "SharedSkillIcons_Wilhelm.AAIcon-WilhelmAA_I1"
AA_ROOTS = (AA_TPS_MOVIE, AA_TPS_TEXTURE)
HUD_AA_MOVIE = "UI_HUD_AAIcons.AA-Wilhelm"
HUD_AA_TEXTURE = "UI_HUD_AAIcons.AA-Wilhelm_I1"
STARTUP_ROOTS = (HUD_AA_MOVIE, HUD_AA_TEXTURE)
UI_PACKAGE = "UI_Wilhelm"
TPS_ICON_GROUP = "SharedSkillIcons_Wilhelm"
TPS_AA_ICON = "SharedSkillIcons_Wilhelm.AAIcon-WilhelmAA_I1"
AA_MOVIE = "AAIcon-WilhelmAA"
# the part of the 256x64 action-skill texture BL2's skill screen shows inside the box's frame (x0, y0, x1, y1; measured
# in game twice, 2026-10-04): his TPS image (212x72) is fitted inside it, not to the whole texture, or it spills over the frame
AA_WINDOW = (31, 11, 224, 62)    # bottom 62 (not 58): his face sat above the frame's bottom edge (TPS side by side)
# the box draws a texel 0.938x as wide as tall (measured: 1.51 px/texel across, 1.61 down, at 1080p), so the image is
# fitted in screen proportions and stored that much wider (his face came out narrow, 2026-10-04)
AA_TEXEL_ASPECT = 1.51 / 1.61
# the face panel of TPS's 212x72 image (x0, y0, x1, y1; its drones overhang it): it is what fills the window, its
# bottom edge on the frame's (user, 2026-10-04: "the bottom of his face is supposed to be against the border")
AA_PANEL = (8, 13, 205, 61)
# Gaige's single-icon movies (her streaming package) used as templates: a skill icon and the action skill's
GAIGE_SKILL_MOVIE = "UI_Tulip_SharedSkillIcons_Mech.SkillIcon-Mechro01"
GAIGE_AA_MOVIE = "UI_Tulip_SharedSkillIcons_Mech.AAIcon-MechroAA"
GAIGE_STREAMING = "GD_Tulip_Mechro_Streaming_SF"
TPS_STREAMING = "GD_Enforcer_Streaming_SF"


def skills(src):
    """{skill path: TPS icon name} of every SkillDefinition under ROOTS that names an icon."""
    out = {}
    for j in range(1, len(src.exports) + 1):
        p = src.obj_path(j)
        if p.startswith(ROOTS) and p.count(".") == 2 and src.class_of(j).endswith("SkillDefinition"):
            icon = wi.export_props(src, j).get("SkillIconTextureName")
            if icon and icon != "None":
                out[p] = icon
    return out


def tps_only(src):
    """Exports under ROOTS whose class BL2 lacks (to retype)."""
    return [src.obj_path(j) for j in range(1, len(src.exports) + 1)
            if src.obj_path(j).startswith(ROOTS) and src.class_of(j) in TPS_ONLY_CLASSES]
