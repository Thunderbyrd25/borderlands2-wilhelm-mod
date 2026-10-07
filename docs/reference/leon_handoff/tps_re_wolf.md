# TPS RE: Wolf (GD_Cork_PersonalAssistant), how he flies, patrols, attacks and glows

Read-only reverse engineering of BorderlandsPreSequel.exe (TPS), Borderlands2.exe (BL2), both games' script
packages (WillowGame/GearboxFramework/Engine .upk) and the TPS carrier `GD_Enforcer_Streaming_SF.upk`.
Scratch scripts are in `<scratchpad>/re_wolf/`. The main ones are `aitree.py` (AI tree), `bpd2.py` (BPD dump that
also prints the event output ids), `partial.py` (best-effort bytecode), `nd.py`/`nd2.py` (x86), `vt2.py`
(vtables), `xr.py` (call xrefs), `fieldw.py` (field writes) and `bodycomp.py` (switch bindings).
Addresses are image VAs (base 0x400000). "TPS 0x.." means BorderlandsPreSequel.exe and "BL2 0x.." means Borderlands2.exe.

---------------------------------------------------------------------------------------------------------------
## 0. Wolf's AI tree as cooked (TPS `WillowAIDef_PersonalAssistant.NodeList`, 15 AITreeData nodes)

```
N0  Priority "Tree"                       children [N1, N2, N14]
N1    Action GoToScriptedDestination_86
N2    Priority  children [N3, N4, N8, N9]  Conditions [Flag291, Flag292, Flag293, None]
N3      Action Idle_114   (IdleTime 1.5..1.5)            TimedReset 9999        <- Flag291: IntroComplete IsFalse
N4      Priority children [N5,N6,N7] Conditions [Flag288, Flag289, None]       <- Flag292: Desummon IsTrue
N5        Action FlyAnimAttack_125 (Anim_PersonalAssistant_Kamazi, Range 0.., VisionAngle 360) TimedReset 3.0  <- KamaziActive
N6        Action Patrol_248 (1100/550)  bStopIfCannotRun                                                       <- KamaziActive
N7        Action PlayCustomAnimation_53 (Anim_PersonalAssistant_Desummon)  TimedReset 9999
N8      Action Patrol_249 (no overrides -> class defaults 500/1024)                                           <- Flag293: TeleportHold IsTrue
N9      Priority children [N10..N13] (no conditions)
N10       Action SwoopAttack_85 "Dive Bomb"
N11       Action FlyAnimAttack_126 (Anim_PersonalAssistant_Ground_Attack, Range 500..1024, VisionAngle 45) TimedReset 3.0
N12       Action Patrol_250 (1100/550)  CanRunIf FlagExpressionEvaluator_290 (Flag_IsFlightModeFlying IsTrue),
                                       bStopIfCannotRun, NodeName "If Flag_IsFlightModeFlying"
N13       Action Idle_115  FollowType Follow_Master, DistMin 512, DistMax 1024, CheckRate 0.1
N14   Action Patrol_251 (1100/550)
```
Evidence: `re_wolf/aitree.py` decode, plus the actions and evaluators dumped by `re_wolf/actions.py`. Reading
`Conditions[i]` as the gate for `Children[i]` is my INFERENCE: the arrays are parallel and the meaning fits. The
native evaluator that applies them is UNREAD (see U2).

Flag setters found in the carrier (`re_wolf/users.py`):
- OnBehaviorSequenceEnabled (AI seq) clears Desummon, IntroComplete and AlphaStrikeReady.
- The intro action's Stop sets IntroComplete=true.
- OnSpawned sets KamaziActive = (skill `HunterKiller.KillSwitch` active).
- ActionSkill_AirPower's OnWolfDeactivate sets Desummon=true.
- CheckDespawn sets Desummon=true when the action skill is no longer running.
- **TeleportHold is never set by anything in the carrier**, so N8/Patrol_249 never runs from carrier data.

---------------------------------------------------------------------------------------------------------------
## Q1. Flight-mode flags: who sets them and on which object

1. **Nothing sets Flag_IsFlightModeFlying. It is computed on demand.** The cooked `GD_AI_Flags.Misc.Flag_IsFlightModeFlying`
   (FlagDefinition) has ContextResolverChain = `WillowMindAttributeContextResolver_0` and
   ValueResolver = `ObjectFunctionFlagValueResolver_0 {FunctionName='IsFlightModeFlying', CheckRate=0.5}`.
   It is evaluated on **the AI's WillowMind**, and the value is cached for at least 0.5 s.
   `Flag_AboveNavMesh` uses the context `PawnAttributeContextResolver_0` (the pawn) and
   `FunctionName='IsAboveNavMesh'` with the class-default CheckRate 0.2 (`Default__ObjectFunctionFlagValueResolver`).
   Evidence: decode of the carrier exports (`re_wolf/common.py`, see the run that printed GD_AI_Flags.*).

2. **TPS script `WillowMind.IsFlightModeFlying()` (export 99 bytes, TPS only).** Raw bytecode
   `04 9a 38 3a 19 01 02c40000 0900 d0b30000 00 01 d0b30000 38 3a 24 01 16` decodes to
   `return int(WillowNav.FlightMode) == 1`, where 1 = `FlightMode_Flying`. The enum
   `WillowNavigationHandle.EFlightMode` = {0 None, 1 Flying, 2 Stuck, 3 Landing, 4 Walking}, identical in both
   games (`re_wolf/enumlits.py`). For comparison, `WillowMind.IsFlying()` = `WillowNav.WantsToFly()`.
   **BL2 has no `WillowMind.IsFlightModeFlying`** (`disasm.py find` gives 9 matches in BL2 against 11 in TPS). A raw
   scan finds no BL2 script function that reads `WillowNavigationHandle.FlightMode` except
   `Action_SwoopAttack.MoveFurther.PathFind` (`re_wolf/rawrefs.py`).

3. **The TPS resolver has a FunctionName path that BL2 lacks. This is why the flag is always false in BL2.**
   - Schema: TPS `ObjectFunctionFlagValueResolver` = {FunctionName (Name), FunctionCall (Str), CheckRate}. BL2 =
     {FunctionCall, CheckRate} only, so the cooked `FunctionName` has no BL2 property to land in.
   - TPS native: the resolver's vtable 0x165dc18, slot 78 → 0xc89560 (re-evaluates when
     `now - last >= CheckRate`, `[this+0x3c]`) → 0xc80cf0(&FunctionName `[this+0x4c]`, &FunctionCall `[this+0x40]`, Context).
     0xc80cf0 calls `FindFunction(Context, FunctionName)` if the FName is non-None. Otherwise it parses the first
     token of FunctionCall. It requires the function to have flags 0x402 and iNative==0, then ProcessEvent, and
     returns the result as float/int/bool. `IsFlightModeFlying` has FunctionFlags 0x00020002 (Final), so it passes.
   - BL2 native: vtable 0x17956c0, slot 88 → 0xd81940 → 0xd7a160(FunctionCall string, Context). It
     **only** parses FunctionCall. On an empty string the ParseToken call (0x4897b0) fails and the function
     returns 0.
   - Result in BL2: both Flag_IsFlightModeFlying and Flag_AboveNavMesh always read 0 (false). Even a FunctionCall of
     'IsFlightModeFlying' would fail in BL2, because WillowMind has no such function (rule 2).

4. **The FlightMode state itself is native and identical in both exes** (`WillowNavigationHandle` byte at **+0x2d5** in both).
   - Exec thunks (TPS/BL2): IsFlying 0x01165e40/0x0127b9b0, ShouldFly 0x01165e80/0x00d50cd0, WantsToFly 0x011613e0/0x0127b9f0,
     SetWantsToFly 0x01165ec0/0x0127ba30, TickFlying 0x01165f20/0x0127ba90, CheckFlying 0x01165f80/0x0127baf0.
   - Implementations (TPS vtable 0x16fad50 slots +0x1d4..+0x1e8; BL2 vtable 0x18361d0 slots +0x1fc..+0x210):
     - IsFlying: TPS 0xfc94a0 / BL2 0x10d1740. Returns `Pawn.Physics == PHYS_Flying` (pawn+0x9c == 4).
     - WantsToFly: 0xfc94f0 / 0x10d1790. Returns `FlightMode != None`.
     - ShouldFly: 0xfc94c0 / 0x10d1760. Returns `WantsToFly && FlightMode != Walking`.
     - SetWantsToFly(b): 0xfc9500 / 0x10d17a0. If !b, sets None. Else, if currently None, sets Flying.
   - **Initial value:** TPS 0xfcdead..0xfcdec0 (function 0xfcde30, which caches mind `[+0x2a4]` and pawn `[+0x2a8]`) and
     BL2 0x1113f72..0x1113f85. If FlightMode==None and the pawn's AIClass exists, then
     `FlightMode = (AIClass.Physics == PHYS_Flying) ? Flying : None`. Wolf's CharClass has `Physics=PHYS_Flying`,
     so **he starts FlightMode_Flying in both games**.
   - All write sites (`re_wolf/fieldw.py 0x2d5`):
     - TPS: 0xfc950c (0) and 0xfc9526 (1) in SetWantsToFly; 0xfc9753 (4, TickFlying: Landing → Walking when vfunc+0x1ec
       returns true); 0xfcdec0 (init); 0xfdf646 (1), 0xfdf786 (2), 0xfdf8c1 (1) and 0xfdf918 (3) in CheckFlying.
     - BL2: the same set at 0x10d17ac, 0x10d17c6, 0x10d19f3, 0x1113f85, 0x1101f76, 0x11020b6, 0x11021f1 and 0x1102248.
   - CheckFlying (TPS 0xfdf5c0) runs only while WantsToFly, rate-limited by `[nav+0x350]`. Outline: it sets Flying when
     `[mind+0x864]->[+0x3b0] <= 0`. While Flying, if the pawn moved less than an expected distance and nav flag 0x10
     is set, it sets Stuck. A nav-mesh projection result sets Flying (1) or Landing (3). The exact thresholds are UNREAD (U7).
   - Script-side setters: `Behavior_AISetFlight` (TakeOff calls SetWantsToFly(true) + PHYS_Flying; Land calls
     SetWantsToFly(false) + PHYS_Falling, same in both games). TPS/BL2 `Action_SwoopAttack.MoveFurther.PathFind`: if there
     is no valid path && WantsToFly && FlightMode==Walking, it sets FlightMode=Flying.
   - No other native SetWantsToFly(true) caller was found. The only slot-0x1e0 vcall with an argument is the exec thunk
     (`re_wolf/vcall2.py`).

5. **Flag_AboveNavMesh does nothing in TPS.** Its only reader, FlagExpressionEvaluator_413, belongs to
   `Behavior_Conditional_303` (AI seq BehaviorData2[14]), and that behaviour is **not the target of any output link**
   (an orphan; `re_wolf` link scan). `WillowPawn.IsAboveNavMesh` is native in both games (TPS 0x01137180, BL2 0x0124f900).
   Other orphans in the same graph: Behavior_SetAIFlag_256 and Behavior_Conditional_307 (Afterburner) → Switch_390.

6. **Flight-related things TPS has and BL2 lacks** (native table diff in `re_wolf`, schema diff in `schemadiff.py`, defaults in `defaults.py`):
   - Natives: `UWillowActionSequencePawnexecAdjustFlyHeight` (0x01163230 → impl 0xec3410),
     `AWillowAIPawnexecIsAirborne`, `AWillowPawnexecIsAirborne`, `AWillowAIPawnexecNoFailSetPawnLocation`,
     `UProjectileDefinitionexecOnCloseToTarget`, and the FunctionName branch of the flag resolver (rule 3).
   - Properties:
     - `AIClassDefinition.FlyMinHeightFromGround` (TPS default **280.0**) and `.bFlyRestrictMovement`.
     - `WillowAIPawn.FlyMinHeightFromGround` (copied from the AIClass in TPS `WillowMind.ApplyCharacterClassDefaults`: raw
       refs at +0x266/+0x27a/+0x28c; full decode UNREAD).
     - `PopulationOpportunityDen.MaxFlyHeight/bFlyRestrictMovement`.
     - `Action_Patrol.PatrolRadiusForPlayerMaster/PatrolHeightForPlayerMaster` (class defaults 500/1024).
     - `Action_SwoopAttack.bCanRunIfFlightModeIsWalking/Landing/Stuck` (class defaults true).
     - `Action_FlyAnimAttack.bMoveToAttackRange` (default true).
     - `WillowAIMoveNode.bIsFlyingNode`, `WillowPopulationPoint.bOnlySpawnsFlyers`.
   - Script functions: `WillowMind.IsFlightModeFlying`, `Action_SwoopAttack.IsFlying`.
   - Identical in both games: the FlightMode machine (rule 4), IsAboveNavMesh, GetFlyNavMeshCheckDist and the other
     AIClassDefinition Fly* defaults (bUseSimpleFlight true, FlyMaxRotationModifier 2.0, FlyBlockedDistModifier 1.25,
     FlyLookAheadTime 1.0, FlyNavMeshCheckDist 2048, FlyStartSlowPct 0.2, FlyStopSlowPct 0.1, FlyExtentModifier 1.0).

---------------------------------------------------------------------------------------------------------------
## Q2. How Wolf moves

7. **Speeds (cooked data).**
   - CharClass: AirSpeed 800, GroundSpeed 1000, AccelRate 2000, FlyLookAheadTime 0.0, RotationRate raw `aaaa0100 55550300 0`.
   - Graph stances: `Stance_PersonalAssistant_Patrol` SpeedScale 1.0 (class default) and RotationScale 0.16;
     `_Offensive` SpeedScale **1.6** (800×1.6 = **1280**, the speed you measured) and RotationScale 0.16;
     `_Kamikaze` SpeedScale **2.0**.
   - `SetPawnMovementSpeed(byte)` takes `StanceTypeDefinition.EDefaultStance` (0 Patrol, 1 Run, 2 Sprint, ...).

8. **Patrol around the PlayerMaster: TPS script `Action_Patrol` (no native class; same natives in both).**
   - `GetPatrolState` (TPS, partial decode), in order:
     1. `Target!=None && bTryToHideIfProvoked` → 'TryToHide'. bTryToHideIfProvoked is the class default **true**;
        Wolf's patrols do not override it.
     2. `Mind.LastPatrolNode!=None` → 'FollowMoveNodes'.
     3. `Mind.IsTooFarFromHome() && (!bIsPatrolling || state=='RunHome')` → 'RunHome'.
     4. `CheckForPerch(false,true)`; if PatrolPerch → 'PatrolPerch'.
     5. **`(GetPopOpDen()!=None || Pawn.PlayerMaster!=None) && TimeSeconds >= TimeOfNextRandomPatrol`** → 'PatrolRandom'.
     6. Otherwise 'PatrolWait'.
   - BL2 `GetPatrolState`: rule 1 additionally requires `!TargetTooFar()`, and **rule 5 requires a Den (no PlayerMaster
     alternative)**. So in BL2 a den-less Wolf can never enter PatrolRandom and sits in PatrolWait (ClearPath, face forward).
   - `GetRandomHomeLocation` (TPS 578 bytes, fully decoded):
     ```
     Den = Mind.GetPopOpDen()
     if (Den != None || Pawn.PlayerMaster != None):
        if Den: H = 2*Den.DenHeight; R = Den.PatrolRadius; L = Den.Location
        else:   H = 2*PatrolHeightForPlayerMaster; R = PatrolRadiusForPlayerMaster; L = PlayerMaster.Pawn.Location
        L.X += R*2*(FRand()-0.5);  L.Y += R*2*(FRand()-0.5)
        if Pawn.Physics == PHYS_Flying: L.Z += 0.5*FRand()*H; AdjustFlyHeight(L); return L
        else: L = GetPointOnGround(L, H); if IsZero(L): L = Pawn.Location; return L
     return Pawn.Location
     ```
     For Wolf (R=1100, H=1100) the point is uniform in a **2200×2200 square** centred on the master pawn, with Z = master
     Z + [0, 550), then AdjustFlyHeight. **It is not an orbit.** BL2's version (398 bytes, raw refs) has only the Den
     branch, so with no den it returns `Pawn.Location`.
   - `AdjustFlyHeight(out L)` (TPS only, impl 0xec3410):
     - If `Mind.GetPopOpDen()` (vfunc 0x5ac) and `Den.bFlyRestrictMovement` (flag 8 @+0x210), clamp
       `L.Z <= Den.Z + Den.MaxFlyHeight(@+0x224)`.
     - Then with `MinH = Pawn.FlyMinHeightFromGround (@+0x1358)`, if MinH > 0: `G = GetPointOnGround(L, MinH)`
       (vfunc +0x17c, confirmed through exec thunk 0x01163180). If G≠0 and `G.Z+MinH > L.Z`, set `L.Z = G.Z+MinH`.
     - So Wolf's patrol, swoop and attack goals are raised to ≥ 280 uu above the ground found by the trace.
   - PatrolRandom.PathFind (both games): if a path is already valid, return. Otherwise
     `CreateVectorPath(GetRandomHomeLocation())`, and if valid `SetFacingPolicy(3, , PatrolLoc)`, else ClearPath.
   - TPS PatrolRandom.BeginState also calls `SetPawnMovementSpeed(0=STANCE_Patrol)`, `CheckCloaked(5)` and `InvalidatePath`.
     BL2 only sets the CheckFullyBlocked timer. RunHome.BeginState is TPS only.
   - `Action_Patrol.Start`: TPS sets bIsPatrolling. BL2 also calls ShowDesignError when the AI has a target.
   - Patrol is re-chosen through `TimeOfNextRandomPatrol = Now + GetAIRangeTime(TimeBetweenPatrolMovement)`. Wolf does not
     set TimeBetweenPatrolMovement and the class default object has no value (0..0). The caller of
     UpdateRandomPatrolTimer is UNREAD (U8).
   - TryToHide.PathFind (TPS): if the current location satisfies HideLimits (default LOSLimit), stop. Otherwise
     CreateConstrainedPath from Den.Location, else **PlayerMaster.Location (TPS only)**, else own location.

9. **What the patrol gate does in each game.**
   - TPS, no target: N10 and N11 fail ('NoTarget'). N12 Patrol_250 runs while FlightMode==Flying and wanders the
     2200² box around the player. If FlightMode is not Flying, N13 Idle_115 runs (rule 10).
   - BL2 port: N12 is always blocked (rule 3), so **N13 Follow_Master runs**. Wolf spawns at SpawnLocOffset
     (122.35, -465.1, 77.8), ≈486 uu from the player (Projectile_WolfSpawner BPD, `Behavior_SpawnFromPopulationSystem_3`).
     That is under DistMin 512, so he idles and only moves when the player gets more than 1024 away. That matches
     "never moves".
   - Making the flag true alone would not be enough in BL2: BL2 Action_Patrol would still go to PatrolWait (rule 8).

10. **Follow_Master: Action_Idle_115 (same bytecode sizes in both games).**
    - `CanRun` returns 'NoMaster' if `Pawn.PlayerMaster==None`.
    - `GetGoalActor` returns `PlayerMaster.Pawn`.
    - `CheckStateTransition` runs every CheckRate 0.1 s. `ShouldPathToTarget` is true if dist > DistMax 1024 and false if
      dist < DistMin 512; in between it keeps the current path (`PathIsValid`). It then goes to MoveToTarget
      (`CreateActorPath(master pawn)`) or Idle.
    - `Start` sets `SetPawnMovementSpeed(1=STANCE_Run)`. No IdleTime is set, so there is no IdleFinished.
    - `PlayerMaster` comes from `WillowAIPawn.UpdatePlayerMaster`, which is the same in both games:
      `PlayerMaster = WillowPlayerController(Owner)`, so **Wolf's Owner must be the PC**.

11. **SwoopAttack_85 "Dive Bomb" (script; TPS vs BL2 diffs).**
    - Cooked values: SwoopFarDistance 1200, SwoopFarHeight 500, SwoopCloseDistance 650, SwoopCloseHeight 150,
      SwoopAttackDistances=[{Distance 1200}], all three bCanRunIfFlightModeIs* = false.
    - `CanRun`: base CanRun first, then 'NoTarget', then `!IsFlying()` → 'NotFlying'.
    - TPS `Action_SwoopAttack.IsFlying` (raw bytecode: switch on `MyNavHandle.FlightMode`) returns:
      Flying → true; Stuck/Landing/Walking → the matching bCanRunIf* flag; None → false.
      **For Wolf, he swoops only when FlightMode==Flying.**
      BL2 has no override, so it uses `WillowActionSequencePawn.IsFlying` = `MyNavHandle.WantsToFly()` (any mode except
      None) and ignores the bCanRunIf* flags (they do not exist in BL2).
    - `Start`: state MoveFurther, `SetPawnMovementSpeed(1)`, bWantsToFireWeapon = bShootTarget.
    - MoveFurther.PathFind: goal = `Target.Loc − normal2D(Target−Pawn)·1200·1.1` (1320 uu on the near side), Z += 500
      if the target is not PHYS_Flying, then **AdjustFlyHeight (TPS only)**.
    - MoveFurther.Update: when dist > 1200 or bFlightFullyBlocked, it calls `TriggerBehavior('Turn')` and goes to
      MoveCloser (it also calls SetAllTriggered(true) if dist < ClosestAttackDist).
    - MoveCloser.PathFind: path to `GetGoalLocation()` = target loc (or the cached loc) + AttackOffset
      (Z+150 if the target is not flying, plus a side Offset if bUseOffset), then **AdjustFlyHeight (TPS only)**.
    - MoveCloser.Update: for each untriggered SwoopAttackDistances[i] with distToGoal < 1200 (and not at
      LastAttackLocation), `TriggerBehavior(BehaviorOutputs[i+2])` = **'Attack'**, mark it triggered and cache the target
      location. When distToGoal < 650, `Finish()`.
    - Defaults `BehaviorOutputs`: Swoop = [Start, Stop, Attack, Turn]; FlyAnimAttack = [Start, Stop, Attack].

12. **FlyAnimAttack_126 / _125.**
    - `ActivateEvent` sets ActualRange = Range + target CylinderRadius (both games).
    - TPS `CanRun` adds 'OutOfAttackRange' when `!bMoveToAttackRange && !ValidAttackLoc(pawn)`. Wolf leaves
      bMoveToAttackRange at its default true, so this gate is inert.
    - TPS `GetAttackLoc` = `TargetRec.Targetable.GetTargetableLocation()` followed by **AdjustFlyHeight (TPS only)**.
    - MoveToTarget.PathFind: goal = AttackLoc + 0.5·(Min+Max)·normal(Pawn − AttackLoc), i.e. (500+1024)/2 + target
      radius from the target on Wolf's side. Wolf has `bAttackFromOppositeSideOfMaster=false`.
    - `Start` sets a CheckRate (default 0.1) timer and bWantsToFireWeapon=bShootTarget.
    - Attack.BeginState calls `TriggerBehavior('Attack')`.
    - The tree adds a 3.0 s TimedReset on N5 and N11.

13. **No leash on attacks found in TPS script or data.**
    - `WillowMind.IsTooFarFromHome` is native (TPS 0xfca6a0 / BL2 0x10d0af0, same code) and **den only**: it compares
      the 2D distance from the den with a den field (+0x22c TPS / +0x234 BL2). Without a den it is always false.
    - Swoop and FlyAnimAttack never test the distance to the master.
    - Wolf's AIDef does not override `TargetSearchRadius` (default **4096**) or `TargetingDef`
      (`GD_AI_Targeting.Targeting_ShortRange`). Both are identical in BL2 (`re_wolf/tgt.py`).
    - The centre and filtering of the native target search are UNREAD (U5). As far as I could read, nothing TPS-specific
      keeps him closer to the player than BL2 does.

14. **Teleport.**
    - Wolf's Default sequence event `TeleportToPlayer` runs `OzBehavior_TeleportDoppel` (Context = InstanceData var #10,
      TeleportLocation = BVAR_BinaryMath var #13).
    - This is a **TPS-only class (absent in BL2)**. Its script: get `IBodyPawn.GetAWillowAIPawn`, zero Velocity.Z, then
      `SetLocation(TeleportLocation)`, else `WillowAIPawn.NoFailSetPawnLocation` (TPS-only native). It then calls
      SetRBPosition/Rotation, sets PHYS_Falling if PHYS_None, PlayTeleportEffect if teleportEffect, and SetRotation.
    - `TeleportToPlayer` is sent by `PlayerEvents_Enforcer` BPD event **`TeleportWolf`** → Behavior_RemoteCustomEvent_7.
      Who raises `TeleportWolf` is UNREAD (U3). `TeleportHold` (N8) is never set.

15. **Targets from the action skill.**
    - `PersonalAssistActionSkill.SetAutoAimTarget(T)` (decoded in tps_personalassist_script.txt): when locking, it calls
      `GRI.InitNPCEnemy(true,T)`, `OnTargetAquired` (native event), then
      `Wolf.Mind.AIComponent.AddTarget(T).BonusPriority = TargetLocPriority` and `SetScriptedTarget(T)`. When unlocking it
      calls InitNPCEnemy(false), OnTargetRemoved and `ForceRemoveTarget`.
    - Callers:
      - OnActionSkillStarted (if TargetLockSkill or OmegaStrikeSkill is active).
      - StartActionSkillActiveAbility (TargetLockSkill).
      - SetInstanceData case 'TargetLock' → SetAutoAimTarget(Pawn(obj)).
      - SetInstanceData case 'PersonalAssistant' replays WantedTargetLock.
      - OnActionSkillTick/DeactivateWolf call it with None.
    - Otherwise Wolf picks targets with his own AI perception (rule 13). The source of the 'TargetLock' datum is not in
      the carrier (U6). `InitNPCEnemy` is **TPS only** (BL2 has only InitNPCAlly).

---------------------------------------------------------------------------------------------------------------
## Q3. OnCloseToTarget (AirPower_Projectile)

16. **The firing native is TPS only.**
    - `UProjectileDefinition::OnCloseToTarget(ConsumerHandle, Target)` is at TPS **0x10811a0**. It fires the BPD event
      named by L"OnCloseToTarget" @0x174b2d4 and is called by the exec thunk 0x011507d0 and by **0x10a6a32**.
    - The 0x10a6a32 caller is the end of the `AWillowProjectile` per-tick virtual **0x10a59a0** (WillowProjectile vtable
      0x16b3498 slot +0x22c, arg DeltaTime). Its only early exit is `Definition==None`.
    - The test (0x10a6953..0x10a6a12) runs every tick when `Definition([+0x220]) != None` and a homing actor exists
      (`[+0x2d4]` HomingTarget, else `[+0x2d8]`, probably the TPS-only CloakedHomingActor):
      ```
      HL = HomingTargetLocation (sub_10943c0: actor or component/socket of [+0x300]/[+0x304])
      Et = GetCylinderExtent(target)  (0x660a70: CylinderComponent (R,R,H) else GetBoundingCylinder)
      Ep = GetCylinderExtent(projectile)
      fire if |HL.Z - P.Z| <= Ep.H + Et.H   AND   (HL.X-P.X)^2+(HL.Y-P.Y)^2 <= (Ep.R + Et.R)^2
      → Definition.OnCloseToTarget(&Proj[+0x468] consumer handle, homing actor)
      ```
      In words: **it fires when the projectile's collision cylinder overlaps the homing target's cylinder.** There is no
      configurable distance.
    - BL2 has neither the native nor the string, so the event never fires in BL2.
    - AirPower_Projectile BPD (TPS): OnSpawn → `FindHomingTarget(NearestFoe, FOV 360, Range 50000, bBestForwardTarget,
      bRetryIfTargetNotFound)`. OnCloseToTarget, OnHitTheWorld and OnHitDamagableObject(out1/out3) → CauseDamage
      (radius 256) → Detonate.
    - Definition: MaxLifespan 5.0, PHYS_Projectile, Rocket, bStopIfPastTarget, bRetryIfTargetInvalid, SearchRadius 50000,
      TurningRadius 1.0, HomingRotationRate raw (65536,65536,65536).
    - The AI graph throws it with `AIThrowProjectileAtTarget{Speed 2500, AnglePct 0, PredictDistMax 5000, StartSocket FX_Eye}`.

---------------------------------------------------------------------------------------------------------------
## Q4. Eye glow and particle switching

17. **The PSCs are driven by instance-data switches in `BodyClass_Cork_PersonalAssistant.BodyComposition`**
    (`re_wolf/bodycomp.py`). A component is active when the switch value equals its SwitchIdentifier:

    | switch (max) | value → component / template / Color |
    |---|---|
    | Switch_EyeCharge (1) @FX_Eye | 1 → PSC_40515 Part_EXPLoader_Plasma_Blast |
    | Switch_EyeGlow (4) @FX_Eye | 1 → 40516 Part_Loader_EyeGlow Color (0,0,1); 2 → 40517 (2,0,0); 3 → 40518 (1,2,0); 4 → 40519 (2,0,0) |
    | Switch_Scanning (1) @FX_Eye | 1 → 40520 Part_Drone_Scanning_Beam |
    | Switch_Exhaust (1) @FX_Jet | 0 → 40521 Part_Probe_HoverJet_Loop; 1 → 40522 Part_Drone_Jet + 40523 Part_Drone_Contrail |
    | AfterburnerJets (2) @FX_Jet | 1 → 40524 + 40525 HoverJet_Loop; 2 → 40526 + 40527 Part_Drone_Jet |

18. **Who changes them: graph behaviours only.** There is no native: "EyeGlow", "Switch_" and "AfterburnerJets" are not
    exe strings. All `Behavior_ChangeInstanceDataSwitch` objects in the carrier:
    - AI sequence, attack-type events (two events with Start/Stop/Attack outputs):
      - Start: EyeGlow=2 plus stance Offensive or StanceSet_Clear.
      - Attack: EyeCharge=1; +1.0 s Ak_Play_Mon_Probe_Swoop_Blast; +1.0 s Metronome(MaxTickCount 5) firing
        AirPower_Projectile or AirPower_Projectile_Corrosive (and OmegaStrike ×4 if that skill is active, 4.8 s
        cooldown). The metronome's end sets EyeCharge=0. +1.0 s +5.0 s gives a 50% Taunt.
      - Stop: EyeCharge=0, stance Offensive.
    - Kamikaze events:
      - FlyAnimAttack (Kamazi anim) Start: dialog, stance Kamikaze → EyeGlow=4, then 3.0 s → CauseDamage
        (16×EnemyNonWeaponDamage, radius 1000, no falloff) → gibs → ScrambleRespawn/Destroy. Its Attack output →
        Offensive + the same explosion.
      - A second event's Start: EyeGlow=4 → 2.5 s → the same explosion.
    - Patrol-type events: Start → Scanning=1, idle-chatter loop, stance Patrol or Clear. Stop → Scanning=0, stance Offensive.
    - Stance BPDs (OnEnterStance):
      - Patrol: Exhaust=0, then AfterburnerJets = 1 if skill `HunterKiller.Afterburner` else 0.
      - Offensive: Exhaust=1, then AfterburnerJets = 2 if Afterburner else 0.
      - Kamikaze: none.
    - Skill `HunterKiller.Afterburner` BPD_12 sets AfterburnerJets 0/1.
    - The PatrolStance0 BPD_8 Scanning switches are not linked.
    - **EyeGlow 1 (blue) and 3 are never set anywhere in the carrier, and nothing ever resets EyeGlow to 0.**
    - Mapping the 12 `AISeqOp_Action` events to specific actions is by content only (U1).

---------------------------------------------------------------------------------------------------------------
## Q5. Other TPS-native things about Wolf

19. **Binding.**
    - Projectile_WolfSpawner OnExplode runs `SpawnFromPopulationSystem` (factory PopulationFactoryBalancedAIPawn →
      `Pawn_Balance_PersonalAssistant`, DisplayName "Wolf", bUseInstigatorLevel, bIsCriticalActor, SavedReferenceName
      **'PersonalAssistant'**, SpawnLocOffset (122.35,-465.1,77.8) subject to trace) and then
      AddInstanceDataFromBehaviorContext 'MyPersonalAssistant'.
    - TPS `PersonalAssistActionSkill.SetInstanceData` case 'PersonalAssistant' (raw bytecode, NameConst 0x680c):
      1. `PersonalAssistant = WillowAIPawn(obj)`
      2. `PersonalAssistant.PlayerMasterPRI = MyWillowPC.PRI`
      3. `PawnAllegiance.SetParent(MyWillowPawn, PersonalAssistant)`
      4. **`EnablePAName(true)`**
      5. Replay WantedTargetLock.
      6. Reset the drone health/shield HUD caches to -1.
    - `EnablePAName(b)` = `GRI.InitNPCAlly(b, ITargetable(Wolf))`. InitNPCAlly exists in both games.
    - Pawn archetype: Allegiance_Player, PHYS_Flying, bSpawnInFixedPosition, **bTalkOnlyToPlayerMaster (TPS-only property)**.
20. **Death and respawn (script).**
    - `IsLowEnoughToDie` = Wolf None || IsDead || **Health <= 2.0**.
    - OnActionSkillTick (authority) runs, when `!ScrambleActive() && IsLowEnoughToDie()`: EnablePAName(false),
      SetAutoAimTarget(None), RespawnPA(), UpdateUI. It also unlocks when TargetLock is dead.
    - RespawnPA:
      - If bWaitingForReactivation → true.
      - Else, if bRespawnedThisActivation || bWantsDeactivate → DeactivateWolf, false.
      - Else, if ScrambleSkill is active → bWaitingForReactivation=true, DeactivateWolf, `AddActionSkillTime(ScrambleTimeReturnValue)`.
      - Otherwise DeactivateWolf.
    - ScrambleRespawn re-runs OnWolfActivate once per activation. DeactivateWolf fires OnWolfDeactivate (native event).
    - AirPower BPD OnWolfDeactivate: conditional → Thaw + SetAIFlag Desummon=true, else CallFunction ScrambleRespawn.
    - Desummon drives tree N4: Kamazi attack or Patrol_248 explode if KamaziActive, else PlayCustomAnimation Desummon.
      Start → AIHold 'Unsummoned' (Demigod) + dialog; Stop → ScrambleRespawn/Destroy.
    - CheckDespawn re-checks every 5 s while `ActionSkillState bIsRunning`, else sets Desummon.
21. **TPS-only AI event natives Wolf's graph uses:** `UAIDefinitionexecOnCriticalHitPawn` (Reactions → crit dialog),
    `OnReactToActionSkill`, `OzOnPetDamagedEnemy`, the 8 `APersonalAssistActionSkillexec*` events and
    `WillowAIPawn.NoFailSetPawnLocation`. BL2 has OnKilledPawn, OnSpawned, OnTimerEvent and OnRevivedPlayerMaster.

---------------------------------------------------------------------------------------------------------------
## What BL2 lacks (summary)
- The FunctionName path of `ObjectFunctionFlagValueResolver` (TPS 0xc80cf0), so every TPS flag with FunctionName reads false.
- `WillowMind.IsFlightModeFlying`.
- `Action_Patrol`'s PlayerMaster branch (GetPatrolState, GetRandomHomeLocation and TryToHide) plus its two properties.
- `AdjustFlyHeight` and FlyMinHeightFromGround 280 / den MaxFlyHeight.
- `Action_SwoopAttack.IsFlying` and its bCanRunIf* flags.
- FlyAnimAttack OutOfAttackRange.
- `OnCloseToTarget`.
- `OzBehavior_TeleportDoppel` and `WillowAIPawn.NoFailSetPawnLocation`.
- `InitNPCEnemy`.
- The OnCriticalHitPawn, OnReactToActionSkill and OzOnPetDamagedEnemy AI events.
- PatrolRandom.BeginState's SetPawnMovementSpeed(Patrol).

## UNREAD
- U1. How the 12 `AISeqOp_Action` events of AIBehaviorProviderDefinition_1 map to the 11 actions. The native is not read;
  the event/action pairing in Q4 is by content (patrol-type, attack-type, kamikaze, intro = Idle_114, desummon =
  PlayCustomAnimation_53). Three events are empty.
- U2. The native AI-tree semantics of `Conditions[]`, `CanRunIf`, `bStopIfCannotRun` and `TimedReset`, and the base
  `ActionSequence.CanRun`.
- U3. Who raises the `TeleportWolf` player event. It is not an exe string, not in any decodable TPS script and not
  fired inside GD_Enforcer_Streaming_SF. Other TPS packages were not scanned.
- U4. The value of TeleportDoppel's TeleportLocation input (BVAR_BinaryMath var #13).
- U5. The native target search: where AIDefinition.TargetSearchRadius (4096) is centred, and whether AllegianceParent or
  PlayerMaster filters candidates.
- U6. The source of the 'TargetLock' instance datum (that name is not in the carrier).
- U7. CheckFlying/TickFlying thresholds: `[nav+0x350]`, `[mind+0x864]+0x3b0`, vfuncs +0x1ec/+0x1f0, and GetPointOnGround's trace length.
- U8. The caller of `Action_Patrol.UpdateRandomPatrolTimer` and the state latent code. The full decode of
  `WillowMind.ApplyCharacterClassDefaults` (TPS; only raw property refs).
- U9. The AirPower projectile's own collision extent, which goes into the OnCloseToTarget sum.
- U10. How Wolf's Owner (hence PlayerMaster) is set by the population spawn native.
