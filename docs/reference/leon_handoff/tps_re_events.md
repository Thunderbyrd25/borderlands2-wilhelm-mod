# TPS reverse engineering: PersonalAssistActionSkill natives, the events they fire, and what triggers them

**TL;DR.**
- **The 8 natives are thin event firers.** They contain no logic, randomness or timers. Each fires its own name into the
  action skill's own BPD, using the skill's ConsumerHandle and BVAR_Object params. BL2's
  `BehaviorKernel.ActivateBehaviorEventFromScript` reaches the same kernel core, so the port can make the identical call.
- **The 50/50 Wolf-or-Saint barks are BPD data.**
- **`ScrambleActive` and `OnActionSkillWantsToDeactivate` are tiny scripts.**
- **What triggers the hooks:**
  - Kills: player kills and minion kills both count; for a Wolf kill, Killer = Wolf.
  - Crits on enemies: the player's crits only. Wolf's crits fire `OnCriticalHitPawn` into Wolf's own AI.
  - Crits taken by the owner: any non-friendly crit.
  - Low health: a per-tick check with an edge at `LowHealthPercent` 0.3.
- **Duration:** 35 s plus 2 per Auxillary Tanks grade, applied to the Skill instance's Duration. `ActionSkillTime` is
  the elapsed fraction (or -1 when no timed skill is running).
- **How it ends:** expiry or a hold of F (≥ 0.35 s, `EndActionSkill`). Either way the end is blocked for the first 3 s
  and while Scramble is waiting. Tapping F while active only re-paints a target, and only with Laser Guided.
- **Recall and Saint teardown:** `RecallDrones` is fired by nothing in TPS. `ServerDestroySupportDrone` is fired by the
  AirPower BPD's own `OnActionSkillDeactivated`.
- **Saint creation:** the BPD's spawner projectile creates Saint. The pawn's SetInstanceData forwards
  `MySupportDrone` to the skill.

Source: `BorderlandsPreSequel.exe` (VA = on-disk ImageBase 0x400000) plus TPS cooked script/data packages. Every rule
below cites where it was read. Anything not read is in the UNREAD list at the end; nothing there is filled in.

Method notes (how the offsets were trusted):
- Field offsets come from scratch `layout.py` (UE3 `UStruct::Link` rules over the cooked script, declared order =
  reverse export order). Its computed class sizes equal the registrar sizes pushed in the exe:
  Actor 0x188, ActionSkill 0x240, PersonalAssistActionSkill 0x288, WillowPlayerController 0x1c64,
  OzSupportDrone 0x404, Pawn 0x748, PlayerClassDefinition fields match the code. Known exception: WillowPlayerPawn
  computes 0x1678 against a registrar size of 0x1680. Its `bLowHealth` reads at +0x121c in code against a computed
  +0x1218, with the same bit mask 0x40.
- Script jump targets are in-memory offsets (each 4-byte serialized object ref counts as 8 bytes). Scratch `memoff.py`
  maps them, and every jump in the functions quoted here lands on a statement start.
- "vslot N" = C++ vtable slot index.

---------------------------------------------------------------------------------------------------------------

## A. The native functions (question 1)

**R1. All 8 PersonalAssistActionSkill natives follow one template, with no logic of their own.** None of them has a
condition, random roll, cooldown or timer in C++. Each body:
1. builds a static FName from a UTF-16 literal (once, guarded by a static flag; ctor `0x48fdc0`);
2. builds one `BehaviorVariableValue` per object argument after the handle (`0xcf4940`);
3. calls `this->IIBehaviorProvider(+0x198)->vslot2()` to get the provider definition;
4. calls `0xd04dc0(Handle, Provider, &EventName, EventOutput=-1, NumParams, Params, 0)`.

| native (script name) | exec thunk | C++ body | literal | event name fired | Params, in order (conn index) |
|---|---|---|---|---|---|
| OnWolfActivate(TheConsumeHandle, SkillInstigator) | 0x01124770 | 0x011241f0 | 0x0179aa68 | `OnWolfActivate` | 0 SkillInstigator |
| OnWolfDeactivate(..same..) | 0x01124810 | 0x011242a0 | 0x0179aa88 | `OnWolfDeactivate` | 0 SkillInstigator |
| OnPlayerKillPawn(Handle, SkillInstigator, Killer) | 0x01124350 | 0x01123d60 | 0x0179a974 | `OnPlayerKillPawn` | 0 SkillInstigator, 1 Killer |
| OnPlayerCriticalHitPawn(Handle, SkillInstigator) | 0x01124590 | 0x01123fe0 | 0x0179a9d8 | `OnPlayerCriticalHitPawn` | 0 SkillInstigator |
| OnPlayerLowHealth(Handle, SkillInstigator) | 0x01124630 | 0x01124090 | 0x0179aa08 | `OnPlayerLowHealth` | 0 SkillInstigator |
| OnPlayerInjuredByCriticalHit(Handle, SkillInstigator) | 0x011246d0 | 0x01124140 | 0x0179aa2c | `OnPlayerInjuredByCriticalHit` | 0 SkillInstigator |
| OnTargetAquired(Handle, SkillInstigator, PersonalAssistantPawn, TargetActor) | 0x01124410 | 0x01123e20 | 0x0179a998 | `OnTargetAquired` | 0 SkillInstigator, 1 PersonalAssistantPawn, 2 TargetActor |
| OnTargetRemoved(..same 4..) | 0x011244d0 | 0x01123f00 | 0x0179a9b8 | `OnTargetRemoved` | same 3 |

Excerpt from 0x011241f0 (OnWolfActivate):
```
push 0x179aa68 (L"OnWolfActivate") ; mov ecx,0x19a7ba8 ; call 0x48fdc0      ; static FName
mov eax,[ebp+0xc] ; push eax ; lea ecx,[ebp-0x28] ; call 0xcf4940          ; param0 = Pawn
mov eax,[esi+0x198] ; push 0 ; push &param ; push 1 ; push -1 ; push 0x19a7ba8
call [eax+8]                                                               ; provider = this->GetBPD()
push eax ; push [ebp+8] ; call 0xd04dc0 ; add esp,0x1c                     ; Activate(handle, BPD, name, -1, 1, params, 0)
```
The OnTargetAquired body (0x01123e20) builds params at ebp-0x64, ebp-0x48 and ebp-0x2c from args 2, 3 and 4, then
pushes `3`. The OnPlayerKillPawn body (0x01123d60) builds them at ebp-0x44 and ebp-0x28 from args 2 and 3, then pushes
`2`. The base `AActionSkill` event natives use the same template. For example, OnActionSkillActivated at 0x01122aa0
pushes L"OnActionSkillActivated" and 2 params.

**R2. Each parameter is a `BehaviorVariableValue` with VariableType = 5 = BVAR_Object.**
- `0xcf4940` zeroes 0x1c bytes, writes the object at +0x14 and writes byte 5 at +0x18.
- Struct: `GearboxFramework BehaviorVariableValue {IntValue, FloatValue, VectorValue, ObjectValue@0x14, VariableType@0x18}`.
- The enum was read from GearboxFramework.upk `EBehaviorVariableType`, where index 5 = `BVAR_Object`.

**R3. The event goes into the action skill's own consumer and its own BPD only.**
- Handle: the script passes `ActionSkill.ConsumerHandle`.
- Provider: vslot 2 of the IIBehaviorProvider vtable at this+0x198 (0x016c4594) is `0x01225060: mov eax,[ecx+0x44]`.
  That is this+0x1dc = `ActionSkill.BehaviorProviderDefinition`, which for Wilhelm is
  `GD_Enforcer_Skills.ActionSkill.ActionSkill_AirPower.BehaviorProviderDefinition_0`.
- The core `0xd049d0` walks the consumer's provider registrations and runs the event only where the registration's
  provider equals that BPD.
- Wolf's and Saint's consumers are not touched by the native. They are reached only through the BPD's
  Behavior_CustomEvent (R6).

**R4. BL2 has the same core, so the port can make the identical call.**
- TPS: `BehaviorKernel.ActivateBehaviorEventFromScript` (exec 0x00c8e6d0) → 0x00d04ed0 → core 0x00d049d0. The natives'
  helper 0x00d04dc0 reaches the same core 0x00d049d0, followed by 0x00cf5880.
- BL2: ActivateBehaviorEventFromScript (0x00d859a0) → 0x00e10ae0 → core 0x00e105e0. BL2's own
  `AActionSkill::OnActionSkillActivated` helper 0x00e109d0 → 0x00e105e0, with the same pushes.
- So the exact BL2 equivalent of, for example, OnWolfActivate is:
  `BehaviorKernel.ActivateBehaviorEventFromScript(AS.ConsumerHandle, AS.BehaviorProviderDefinition, 'OnWolfActivate', -1, [ {VariableType=BVAR_Object, ObjectValue=MyWillowPawn} ])`.
- Use Activate, not Broadcast. Broadcast (0x00c8e880 → 0x00d04f40) is a different path.

**R5. How the AirPower BPD binds the parameters** (scratch `evvars.py` on `ActionSkill_AirPower.BehaviorProviderDefinition_0`, EventData2.OutputVariables).
- Event-to-variable links:
  - `OnWolfActivate`: SkillInstigator conn0 → var34 ('Instigator').
  - `OnWolfDeactivate`: conn0 → var0.
  - `OnTargetAquired`: conn0 → var18, conn1 → var52, conn2 → var14.
  - `OnTargetRemoved`: TargetActor conn2 → var35.
  - `OnPlayerKillPawn`, `OnPlayerCriticalHitPawn`, `OnPlayerLowHealth` and `OnPlayerInjuredByCriticalHit` have no
    OutputVariables, so their params are unused.
- Every one of these events: bEnabled True, bReplicate False, bReplicateReliable True, bServerOnly False,
  MaxTriggerCount 0, ReTriggerDelay 0.0.

**R6. Randomness and the routing to Wolf and Saint are BPD data, not C++.**
- In the AirPower BPD, each bark event goes to `Behavior_RandomBranch Conditions [0.5, 0.5]`:
  - out0 is a `Behavior_CustomEvent` with Context var28 = InstanceData `PersonalAssistant` (Wolf);
  - out1 is the same CustomEvent with Context var24 = InstanceData `MySupportDrone` (Saint).
- Variable values were read from the BPD native tail (scratch `tailvals.py`, which ends exactly at the blob end):

| event | branch | CustomEventName |
|---|---|---|
| OnPlayerKillPawn | [27] → [29] Wolf / [19] Saint | `PersonalAssistant_PlayerKill` |
| OnPlayerCriticalHitPawn | [43] → [24] Wolf / [63] Saint | `PersonalAssistant_PlayerCriticalHitPawn` |
| OnPlayerLowHealth | [57] → [45] Wolf / [50] Saint | `PersonalAssistant_PlayerInjured` |
| OnPlayerInjuredByCriticalHit | [60] → [52] Wolf / [49] Saint | `PersonalAssitant_PlayerInjuredCriticalHit` |

- The other events:
  - `OnTargetAquired` → [10] CompareObject(ObjectA = TargetActor) → `AddInstanceDataFromBehaviorContext(PaintingPlayer)` and
    `ActivateSkill(HunterKiller.LaserGuided_Target)` on the target. There is also a dialog `VOBD_PersonalAssistant_Start_Target`
    on PersonalAssistantPawn, gated by bool var12 that is reset 7.0 s later.
  - `OnTargetRemoved` → `DeactivateSkill(LaserGuided_Target)` on TargetActor.
  - `OnWolfActivate` → SpecialMove `Anim_ThrowDrones`, then at +0.10 s SpawnProjectile `Projectile_WolfSpawner`.
  - `OnWolfDeactivate` → Conditional(HealthStateExpressionEvaluator bHealthy=True on InstanceData `MyPersonalAssistant`):
    out1 → OzBehavior_Freeze(Thaw) → SetAIFlag `Desummon`; out2 → Behavior_CallFunction `ScrambleRespawn`.

**R7. `ScrambleActive` and `OnActionSkillWantsToDeactivate` are UnrealScript, not natives.** The ~80-byte exports are
small script bodies; neither name exists as a native in the exe registration table.
- `ScrambleActive()` = `return bWaitingForReactivation;`. Raw bytes: `04 2d 01 <bWaitingForReactivation> 04 3a .. 53`.
- `PA.OnActionSkillWantsToDeactivate()` = `UpdateBlockDeactivate(); super.OnActionSkillWantsToDeactivate();`.
  The ActionSkill version does `bWantsDeactivate = true; ClientActionSkillWantsToDeactivate();`, and that client
  function is an empty body in ActionSkill. PA does not override it.
- Related helpers:
  - `ActionSkill.IsDeactivateBlocked()` = `return bBlockDeactivate;` (raw bytes `04 2d 01 <bBlockDeactivate>`).
  - `PA.UpdateBlockDeactivate()` = `bBlockDeactivate = bWaitingForReactivation || float(GRI.ElapsedTime - TimeStarted) < 3;`.
    Both operands are integer seconds.
  - `PA.IsLowEnoughToDie()` = `PersonalAssistant == None || PersonalAssistant.IsDead() || PersonalAssistant.GetHealth() <= 2.0`.
    Raw bytes `04 84 84 72 ..`; native 178 = LessEqual_FloatFloat; FloatConst 2.0.

**R8. Script callers of the 8 natives, with exact conditions** (memoff-verified block extents):
- `OnWolfActivate`:
  - `PA.OnActionSkillStarted`, unconditionally: `bBlockDeactivate = true; super.OnActionSkillStarted(...)` (which fires
    `OnActionSkillActivated`, see R16) `; OnWolfActivate(ConsumerHandle, MyWillowPawn); bOnWoldDeactivatedCalled = false;`.
    Then `if ((bSetTheTargetActionSkillStarted && LaserGuided active) || OmegaStrike active) SetAutoAimTarget(TheTargetPawn)`.
    Class default `bSetTheTargetActionSkillStarted` = True.
  - `PA.ScrambleRespawn`: `if (bWaitingForReactivation && !bRespawnedThisActivation) { bWaitingForReactivation = false; if (!bWantsDeactivate) { OnWolfActivate(..); bOnWoldDeactivatedCalled = false; bRespawnedThisActivation = true; bWaitingForReactivation = false; } }`.
- `OnWolfDeactivate`: `PA.DeactivateWolf` = `SetAutoAimTarget(None); EnablePAName(false); if (Role == ROLE_Authority && !bOnWoldDeactivatedCalled) { bOnWoldDeactivatedCalled = true; OnWolfDeactivate(..); PersonalAssistant = None; }`.
  It is called from `PA.OnActionSkillEnded` and from `RespawnPA` (R20).
- `OnTargetAquired` / `OnTargetRemoved`: `PA.SetAutoAimTarget(Target)`.
  - If `IsLowEnoughToDie() || bWantsDeactivate`: `WantedTargetLock = WillowPawn(Target); Target = None`.
  - If `TargetLock == Target`: return.
  - If TargetLock != None: `GRI.InitNPCEnemy(false, TargetLock); OnTargetRemoved(ConsumerHandle, MyWillowPawn, PersonalAssistant, TargetLock); PA AIComponent.ForceRemoveTarget(TargetLock); TargetLock = None`.
  - If the new Target is a WillowPawn that passes the friendly-fire check (`IsFriendlyFire` / `IsVulnerableToInjuredFriendlyFire`):
    `GRI.InitNPCEnemy(true, T); OnTargetAquired(ConsumerHandle, MyWillowPawn, PersonalAssistant, T); AIComponent.AddTarget(T).BonusPriority = TargetLocPriority (100.0, class default); SetScriptedTarget(T); TargetLock = T`.
- `OnPlayerKillPawn` / `CriticalHitPawn` / `LowHealth` / `InjuredByCriticalHit`: the four `OnActionSkill*` overrides
  call super, then the native with `(ConsumerHandle, MyWillowPawn[, Killer])`. The CriticalHitEnemy override drops
  `HitPawn`; only MyWillowPawn is passed.

---------------------------------------------------------------------------------------------------------------

## B. The TPS triggers of the script hooks (question 3)

**R9. `OnActionSkillKilledEnemy`: the player's kills and the minions' kills both count, and Wolf's kill passes Wolf as Killer.**
- Chain: `WillowAIPawn.Died` (victim) → `<pawn>.KilledEnemy(Victim, Killer)` → `WillowPawn.NotifyActionSkillOfKilledEnemy`
  → `if (IsActionSkillRunning()) MyActionSkill.OnActionSkillKilledEnemy(aTargetPawn, aKiller)`.
- `IsActionSkillRunning` (vslot 0x6c4 = 0x0103ca00) is `MyActionSkill(+0xdf0) != NULL`.
- `WillowAIPawn.Died`, decoded from +0x41:
  - `if (Killer != None && Killer.Pawn.IsHumanControlled()) { P = WillowPawn(Killer.Pawn); if (P != None) P.KilledEnemy(Self, P); }`
  - `else if (Killer != None) { M = WillowAIPawn(Killer.Pawn); if (M != None && M.PlayerMasterPRI != None) { PC = WillowPlayerController(M.PlayerMasterPRI.Owner); P = PC != None ? WillowPawn(PC.Pawn) : None; if (P != None) { [revive-master branch]; P.KilledEnemy(Self, M); } } }`
  - So Wolf's kill fires OnPlayerKillPawn with Killer = Wolf, provided `Wolf.PlayerMasterPRI` is set.
    `PA.SetInstanceData('PersonalAssistant')` sets it (R19).
- Other KilledEnemy callers, not traced further: WillowVehicle.Died, WillowProjectile.TakeDamage/TakeRadiusDamage.
- For the port: BL2 has the same chain, but its `KilledEnemy` / `OnActionSkillKilledEnemy` take only the victim
  (BL2 schema: no Killer param).

**R10. `OnActionSkillCriticalHitEnemy`: only the player's own crits.** It is fired from `WillowPawn.TakeDamage` on the
victim (serialized offsets 0x031d to 0x049b):
```
P = (InstigatedBy != None) ? WillowPlayerPawn(InstigatedBy.Pawn) : None
if (P != None) { P.LastCombatActionTime = now
  if (Pipeline != None && Pipeline.DamageSummary.bWasCrit) { D = GetDialogGlobals()
    if (P.DialogComponent != None && D != None) {
      if (IsDead()) {DET_CriticalHitKill; PostPlayerEvent(13)} else {DET_CriticalHit; PostPlayerEvent(14)}
      NotifyActionSkillOfCriticalHitEnemy(Self, P) } } }     // runs after either branch (jump 0x065b lands on it)
```
- `NotifyActionSkillOfCriticalHitEnemy(T, P)` = `if (P.IsActionSkillRunning()) P.MyActionSkill.OnActionSkillCriticalHitEnemy(T)`.
- It fires on every crit hit by a WillowPlayerPawn instigator, including the killing crit. There is no IsFriendly
  check in this branch and no cooldown.
- Wolf's crits do not reach it, because Wolf's controller pawn is a WillowAIPawn. Wolf's crits go to Wolf's own AI
  instead: `WillowPawn.TookDamageFromEnemy`:
  - `if (bWasLastDamageACriticalHit && InstigatedBy != None) { M = WillowAIPawn(InstigatedBy.Pawn); if (M != None && M.PlayerMaster != None) M.AIClass.AIDef.OnCriticalHitPawn(M.ConsumerHandle, Self); }`.
  - Native `UAIDefinition::execOnCriticalHitPawn` 0x00c61ca0 → 0x00c60db0 fires L"OnCriticalHitPawn" (0x0165a15c) into the
    AIDefinition's BPD (provider at +0x3c), 1 param = victim. This is the event Wolf's "Reactions" sequence listens for.
  - The same function calls `OzOnPetDamagedEnemy` (0x00c61e00 → 0x00c60f00) for any pet damage.

**R11. `OnActionSkillOwnerCriticalHit`: the owner was crit by a non-friendly.** It is fired from `WillowPawn.TakeDamage`
on the owner (serialized 0x0555 to 0x063f):
- `dmg = Pipeline != None ? Pipeline.DamageSummary.FinalDamage : Damage`.
- `if (dmg > 0.001 && !IsFriendly(InstigatedBy) && bWasLastDamageACriticalHit) { DET_DamagedCritical dialog; PostPlayerEvent(25); NotifyActionSkillOfCriticalHit(); }`.
- `NotifyActionSkillOfCriticalHit` = `if (IsActionSkillRunning()) MyActionSkill.OnActionSkillOwnerCriticalHit()`.
- Every qualifying hit fires it; there is no cooldown in code.
- `bWasLastDamageACriticalHit` is reset to False as the first statement of TakeDamage. Where it is set True: UNREAD.

**R12. `OnActionSkillOwnerLowHealth`: an edge-triggered C++ check that runs every tick, at 30 % health for Wilhelm.**
- The function is AWillowPlayerPawn vslot 492 (+0x7b0) = 0x0109fea0. Its slot is in vtable 0x0174ef00 at 0x0174f6b0;
  vtable 0x0174ef00 is written by the ctor 0x010b4010, which the AWillowPlayerPawn registrar at 0x010b765b uses.
- It is called every tick:
  - `AActor::Tick` (vslot 116, 0x007eb850) calls vslot 139 (+0x22c) at 0x007eb9bb.
  - WillowPlayerPawn's vslot 139 is 0x01099740. It calls `[vt+0x7b0]` at 0x01099764.
  - The WillowPlayerPawn Tick (vslot 116, 0x00c64c70) reaches AActor::Tick through 0x008a5f60.
- Body (field names checked against computed offsets):
```
C = Pawn.Controller(+0x1ac); return unless C IsA WillowPlayerController (class 0x19a26b0)
PCD = C.PlayerClass(+0xc40); return if None
ratio = Health / MaxHealth        (0x89d400 reads HealthVar/HealthPool, 0x8b2810 HealthPool max)
if (PCD.LowHealthPercent(+0x3c0) > ratio) { if (!bLowHealth) { bLowHealth = 1;
        RunBehaviors(PCD.OnLowHealth(+0x3c4), Pawn)                    ; 0xbf6fe0
        X = C.MyWillowPawn(+0xc30); if (X && X.MyActionSkill(+0xdf0)) X.MyActionSkill.eventOnActionSkillOwnerLowHealthEvent() } }
else if (ratio >= LowHealthPercent && bLowHealth) { bLowHealth = 0; RunBehaviors(PCD.OnLowHealthRecover(+0x3d0), Pawn) }
```
- `eventOnActionSkillOwnerLowHealthEvent` is 0x01080b00 (FName global 0x19a62b4 = L"OnActionSkillOwnerLowHealthEvent").
  It runs script `ActionSkill.OnActionSkillOwnerLowHealthEvent` → `OnActionSkillOwnerLowHealth()` → PA →
  `OnPlayerLowHealth`.
- Numbers: `GD_Enforcer.Character.CharClass_Enforcer.LowHealthPercent = 0.3` (TPS Startup; the class default is 1.0).
  OnLowHealth and OnLowHealthRecover are empty for the Enforcer.
- So: fire once when health goes below 30 % while the skill is running. It re-arms only after health is back to
  30 % or more. If health is already below 30 % when the skill starts, nothing fires.
- `WillowPawn.NotifyActionSkillOfLowHealth` exists in script but nothing calls it: no script caller and no exe string.
- For the port: BL2's exe has no `OnActionSkillOwnerLowHealthEvent`, and BL2 script lacks OwnerLowHealth,
  OwnerCriticalHit and CriticalHitEnemy. Of these hooks, BL2 provides only the KilledEnemy chain.

---------------------------------------------------------------------------------------------------------------

## C. Duration, the HUD bar and skill end (question 4)

**R13. Where the duration comes from.** `Skill_AirPower` (GD_Enforcer_Streaming_SF):
- `DurationType = DURATION_Timed`. `InitialDuration` is absent, so it takes the class default; `Default__SkillDefinition`
  stores no value, so it is 0.
- `SkillEffectDefinitions[2]`: AttributeToModify `D_Attributes.SkillAttributes.SkillDuration`, TARGET_Self, MT_PostAdd,
  BaseModifierValue `{BaseValueConstant 35.0, InitializationDefinition GD_Enforcer_Skills.Misc.Init_AuxillaryTanks_DurationCalc, scale 1.0}`.
- `SkillDuration` resolves to the Skill instance's own `Duration` property: a SkillAttributeContextResolver plus
  ObjectPropertyAttributeValueResolver `PropertyName=Duration`.
- `Init_AuxillaryTanks_DurationCalc`: `BASEVALUE_InitializationDefAddsToBaseValue`, ValueFormula
  `Multiplier = Att_AuxillaryTanks_DurationPerLvl (BaseValueConstant 2.0)`, `Level = SkillGradeModifiers.AuxillaryTanks`,
  `Power = 1.0`. That reads as 35 + 2 × the Auxillary Tanks grade (formula evaluator code UNREAD).
- `[3]` adds +35 to `SkillDuration_UI`; this is display only.
- `WillowPlayerController.GetActionSkillDuration()` (exec 0x01145dc0 → 0x01062550) returns
  `SkillManager.vfunc 0x3e4(PC, PlayerSkillTree(+0xc98).GetActionSkill())` → `Skill.Duration (+0x78)`.

**R14. `ActionSkillTime`, the value the HUD bar reads, is the elapsed fraction.**
- It is computed by WPC vslot 450 (+0x708) = 0x01058ae0, called:
  - every tick on authority from `WPC::Tick` (vslot 116, 0x0107be10; call at 0x0107c025 inside `if (Role == 3)`);
  - by `SetActionSkillTime` (exec 0x01137590, which ignores its argument).
- Computation:
```
old = ActionSkillTime; ActionSkillTime = -1.0                    ; const 0x154dbe4
if (WorldInfo.Game IsA WillowGameInfo && PlayerClass && PlayerSkillTree) { S = SkillManager.find(PC, ActionSkillDef)
   if (S && S.Duration(+0x78) > 0 && S.SkillState(+0xa8) == SKILL_Active)
       ActionSkillTime = clamp((WorldInfo.TimeSeconds - S.StartTime(+0xa0)) / S.Duration, 0, 1.0) }
if (changed) bNetDirty
```
- The HUD (UWillowHUDGFxMovie, function 0x00fbb210) reads `WPCOwner(+0x260).ActionSkillTime(+0x15f0)` and compares it
  with CachedActionSkillTime. When a flag at `[[movie+0x490]+0x88] & 8` is set, it instead calls
  `Pawn.MyActionSkill.GetDeferredActionSkillTime()`. The base ActionSkill version returns 0 and PA does not override
  it. The flag's owner is UNREAD.
- `AddActionSkillTime(x)` (exec 0x01147ec0 → vslot +0x70c = 0x01058c00):
  `S.StartTime += S.Duration * min(x, clamp(ActionSkillTime, 0, 1), 1.0)`. This gives back a fraction of the duration,
  never more than has elapsed. Scramble uses it.

**R15. The ActionSkill per-tick native** is AActionSkill vslot 139 (TickSpecial position) = 0x00ee7e80:
- `if (worldTime > NextTick(+0x1a4)) { eventOnActionSkillTick(dt); NextTick = worldTime + TickRate(+0x1a0) }`.
  TickRate has class default 0, so this runs every tick. The FName global 0x19a76e0 is L"OnActionSkillTick".
- 3 ActionSkillTimers (+0x1e0, stride 0xc) fire `0xee4a50` on expiry.
- Authority only:
  - `remaining = GetActionSkillDuration() * (1 - PC.ActionSkillTime)`.
  - If `ActionSkillNearingCompletionTime(+0x214, default 2.0) >= remaining`, it fires the `OnActionSkillNearingCompletion`
    BPD event (0x00ec38d0) once, guarded by bActionSkillNearingCompletionEventFired (0x20 at +0x210).
  - The AirPower BPD has no listener for it.
- `bWantsDestroy` → the world destroys the actor.

**R16. What ends the skill.**
1. **Natural expiry**, in the USkill tick 0x00ef6d10:
   - If `DurationType != 0 && Now >= StartTime + max(Duration, 0)` and `Definition.ActionSkillArchetype != None`:
     - find `CachedActionSkill` (+0xbc) through SkillInstigator → Pawn.MyActionSkill;
     - call `Skill.ActionSkillWantsToDeactivate(AS)` (0x00ec87c0). It fires `AS.eventOnActionSkillWantsToDeactivate()`
       only once per Skill, using Skill.bWantsToDeactivate (bit 2 at +0xb0) as the guard.
     - then `AS.eventIsDeactivateBlocked()` (0x00ec3990; FName L"IsDeactivateBlocked"). If it is False, the Skill's state
       becomes Deactivated (0x00ec7320). If it is True, the Skill stays active and is rechecked every tick.
   - `bDoNotShiftPastCurrentTime` (default True) clamps `StartTime` to now.
2. **PA.OnActionSkillTick** (script): `if (Role == ROLE_Authority && bWantsDeactivate) { UpdateBlockDeactivate(); if (!IsDeactivateBlocked()) { MyWillowPC.ServerEndActionSkill(); return; } }`.
3. **User request.** Hold F → `EndActionSkill` (R17) → `ServerEndActionSkill` →
   `SkillManager.DeactivateSkill(PC, def, false, bTriggeredByUserRequest=true)`.
   - That only acts if `TimeSeconds >= Skill.ActivatedTime + AS.MinimumDuration` (0.5 in the ActionSkill_AirPower
     archetype).
   - It then calls `Skill.ActionSkillWantsToDeactivate(AS)` and `if (!AS.IsDeactivateBlocked()) Skill.Deactivate()`.
   - Because `bBlockDeactivate` is set at start and stays set for 3 whole elapsed seconds (R7), a recall in the first
     3 s is deferred. Item 2 completes it once the block clears.

Teardown chain (script): `Skill.Deactivate` → `WillowPawn.ActionSkillEnded` → `EndActionSkill` → `EnableActionSkill(false)`
→ HUD off; then on authority `MyActionSkill.TearOff()`:
- `bTearOff = true; OnActionSkillEnded(); LifeSpan = 1.0; Pawn.MyActionSkill = None`.
- On a client `TornOff()`: `OnActionSkillEnded(); bWantsDestroy = true`.

`PA.OnActionSkillEnded` = `DeactivateWolf(); EnabledSaintName(false); super`. The super does:
- `OnActionSkillDeactivated(ConsumerHandle, MyWillowPawn)` (native 0x01122b60, 1 param);
- `NotifySkillEvent(78)`;
- `NotifyActionSkillRunTime`;
- clears its refs;
- `ForceUnregisterBehaviorConsumer`.

The start chain is the mirror image: `Skill.Activate` → `WillowPawn.ActionSkillStarted` → `EnableActionSkill(true)` spawns
`ActionSkillArchetype.Class` from the archetype, then calls `OnActionSkillStarted(Self, Controller, PC.CurrentActionSkillTarget)`.

---------------------------------------------------------------------------------------------------------------

## D. Input, RecallDrones and ServerDestroySupportDrone (question 2)

**R17. The action-skill key, from TPS data and script.**
- Bindings (`GD_Enforcer.InputDevices.InputDevice_EnforcerKeyboard`, TPS Startup; the controller uses `XboxTypeS_LeftShoulder`):
  - key `F`, **TapActions** → `InputAction_ActionSkill_Enforcer`: OnBegin `Behavior_ClientConsoleCommand "StartActionSkill"`;
    OnEnd is a ClientConsoleCommand with no Command set.
  - key `F`, **HoldActions** → `InputAction_RecallDrones` (ActionName `EndActionSkill`): OnBegin
    `Behavior_ClientConsoleCommand "EndActionSkill"`.
- Hold threshold: `[WillowGame.WillowPlayerInput] ButtonHoldEventTime=0.35` (TPS DefaultInput.ini line 126; the BL2 ini
  has the same value). The native that tells a tap from a hold: UNREAD.
- `WPC.StartActionSkill` → `ServerStartActionSkill(AutoAimStrategy.GetPreferredTarget if it is a WillowPawn or WillowVehicle)`:
  - not on cooldown and not active → `ActivateSkill`;
  - else `if (SkillDefinition.bCanBeToggledOff)` → DeactivateSkill. For AirPower it is False, the class default.
  - else `if (active && !coolingDown && MyActionSkill.AllowAutomaticActiveAbilityActivation() && AllowNewActiveAbilityActivation(count, nextTime))`
    → `ServerStartActionSkillActiveAbility(Target, true)`.
    - `AllowAutomaticActiveAbilityActivation` returns `bAllowAutomaticActiveAbilityActivation` (True in the archetype).
    - `AllowNewActiveAbilityActivation` checks the `bRestrict*` flags, which are False here, so it passes.
  - `ServerStartActionSkillActiveAbility` → `MyActionSkill.ClientStartActionSkillActiveAbility(...)` and
    `MyActionSkill.StartActionSkillActiveAbility(Pawn, PC, GetActionSkillDuration(), ActionSkillTime, Target)`;
    `NotifySkillEvent(24)`.
  - `PA.StartActionSkillActiveAbility` = super, which fires `OnActionSkillActiveAbilityActivated` (3 params; the AirPower
    BPD has no listener), then `if (LaserGuided active) SetAutoAimTarget(TheTargetPawn)`.
  - So tapping F while active only re-paints a target, and only with Laser Guided. Pressing F does not end the skill.
- A hold (≥ 0.35 s) runs `EndActionSkill` → R16 item 3.

**R18. Nothing in TPS fires `RecallDrones`; the event is dead.**
- `RecallDrones` is not in the exe, as ASCII or UTF-16.
- Of 813 CookedPCConsole packages plus 589 DLC packages, only `GD_Enforcer_Streaming_SF` has the name (scratch
  `namescan.py`, `namescan_dlc.py`; 2 DLC packages were unreadable). In that package only `ActionSkill_AirPower.BehaviorProviderDefinition_0`
  carries it, as its own listened event: RandomBranch → dialog `VOBD_PersonalAssistant_Recalled`.
- The input action is named `EndActionSkill`, not RecallDrones.

**R19. `ServerDestroySupportDrone` is fired by the AirPower BPD itself.**
- `OnActionSkillDeactivated` → `Behavior_RemoteCustomEvent_0` (ProviderDefinitionPathName …`GD_Enforcer_Skills.ActionSkill.ActionSkill_AirPower.BehaviorProviderDefinition`,
  CustomEventName `ServerDestroySupportDrone`; the event has bServerOnly=True).
- `OnActionSkillDeactivated` comes from the native in the teardown chain of R16, so it happens at every skill end:
  expiry and recall alike.
- It runs:
  - `DeactivateSkill(Skill_SupportDroneHealthRegen)`;
  - then Conditional(SkillExpressionEvaluator = `Dreadnought.ZeroHour`): out1 → SpecialMove `GD_SupportDrone.Anims.Anim_ZeroHour`
    on MySupportDrone; out2 → Digistruct_Completed_Part (0.5) → `Behavior_Destroy` on MySupportDrone;
  - also `PostAkEvent Ak_Play_Mon_Probe_Jet_End_Saint` on MySupportDrone.
- The same event (`OnActionSkillDeactivated`) also does `ServerActionKillDeactivated` → `ActivateSkill(GD_Enforcer_Skills.ActionSkill.RetractDrones)`.

---------------------------------------------------------------------------------------------------------------

## E. Saint, Wolf and instance data (question 5)

**R20. Saint (OzSupportDrone) is created entirely by data.** No PA native creates it.
- `OnActionSkillActivated` (native, fired inside `ActionSkill.OnActionSkillStarted`, unconditionally; only
  `TargetPawn=` is authority-gated) → `Behavior_RemoteCustomEvent_2 ServerCreateSupportDrone`.
- On the server, at +0.10 s: MakeVector(0.727239, -0.681832, -0.078918) → VectorMath ToRotator → FromRotator →
  `SpawnProjectile(Projectile_SaintSpawner)`, Context/OwnerContext = var37 'Instigator'. Var15 'Instigator' is set by
  OnActionSkillActivated's SkillInstigator conn0, which is MyWillowPawn.
- `Projectile_SaintSpawner.BPD_1`:
  - OnSpawn: Instigator → var10 'Player'; ChangeSpin; ModifyTimer 0.3 s.
  - TIMEREVENT_Timer2Elapsed / OnHitTheWorld / OnHitDamagableObject → Detonate.
  - OnExplode:
    1. Digistruct particle;
    2. `Behavior_SpawnFromPopulationSystem` (PopulationFactoryInteractiveObject → `GD_SupportDrone.InteractiveObject.IO_SupportDrone`,
       `bSaveActorReference=True`, `SavedReferenceName=MySupportDrone`, InstanceDataContext/MyOwner/Context = Player)
       → SpawnedActor var4;
    3. `AddInstanceDataFromBehaviorContext(DatumName=MySupportDrone, ObjectContext=Saint)` on Context = Player;
    4. `AddInstanceDataFromBehaviorContext(MyOwner = Player)` on Saint;
    5. `Behavior_FollowAllegiance(AllegianceParent = Player)` on Saint;
    6. a particle on Saint.
- Player.SetInstanceData reaches the skill as follows:
  - `WillowPawn.SetInstanceData` first calls `MyActionSkill.SetInstanceData(InstanceData, bAllowDuplicateNames)`. Only if
    that returns false does it try Controller, then the pawn's own InstanceDataState.
  - In `PA.SetInstanceData`, case `'MySupportDrone'` → `SupportDrone = OzSupportDrone(InstanceData.Object); EnabledSaintName(true);`
    then break to `return super.SetInstanceData(..)`. The partial decode places the `MySupportDrone` case before the
    `default:`; the break target is not fully proven (UNREAD).
  - `PA.GetInstanceData('MySupportDrone')` returns `SupportDrone`. That is how the AirPower BPD's InstanceData variables
    named `MySupportDrone` resolve to Saint.
- Wolf takes the same route:
  - `Projectile_WolfSpawner.BPD_1` OnExplode: `SpawnFromPopulationSystem(SavedReferenceName=PersonalAssistant, InstanceDataContext=Player)`,
    then `AddInstanceDataFromBehaviorContext(MyPersonalAssistant = Wolf)` on Player.
  - `PA.SetInstanceData('PersonalAssistant')`: `PersonalAssistant = WillowAIPawn(obj); PersonalAssistant.PlayerMasterPRI = MyWillowPC.PlayerReplicationInfo; PawnAllegiance.SetParent(MyWillowPawn, PersonalAssistant); EnablePAName(true); if (WantedTargetLock != None) { SetAutoAimTarget(WantedTargetLock); WantedTargetLock = None; }`
    resets the 8 drone HUD caches to -1, and returns True.
- Destruction: R19 (BPD `Behavior_Destroy` / ZeroHour move).
  - `PA.DestroyOwnedInstanceData` = `PersonalAssistant = None; SupportDrone = None; super` (InstanceDataHelper.DestroyOwnedInstanceData(InstanceState)).
  - `PA.OnActionSkillEnded` → `EnabledSaintName(false)` (GRI.InitNPCAlly(false, SupportDrone)).

**R21. Wolf death and Scramble** (`PA.OnActionSkillTick`, memoff-verified):
- `if (Role == Authority && PersonalAssistant != None && !ScrambleActive() && IsLowEnoughToDie()) { EnablePAName(false); SetAutoAimTarget(None); RespawnPA(); }`
- then `UpdateUI(dt); if (TargetLock != None && TargetLock.IsDead()) SetAutoAimTarget(None)`.
- `RespawnPA` (partial decode only):
  - authority: `if (bWaitingForReactivation) return true; if (bRespawnedThisActivation || bWantsDeactivate) { DeactivateWolf(); return false; }`
  - `if (Scramble active) { bWaitingForReactivation = true; DeactivateWolf(); if (ScrambleTimeReturnValue != None) MyWillowPC.AddActionSkillTime(ScrambleTimeReturnValue.GetValue(MyWillowPC)); return true; }`
  - otherwise `DeactivateWolf(); return false`.
- Without Scramble the skill (and Saint) keeps running after Wolf dies, until the duration ends.
- Respawn path: DeactivateWolf → BPD `OnWolfDeactivate` → if Wolf is not healthy → `CallFunction ScrambleRespawn` → `OnWolfActivate`
  again (R8).
- While `bWaitingForReactivation` is set, `bBlockDeactivate` is True, which holds off expiry (R16).

---------------------------------------------------------------------------------------------------------------

## UNREAD (not read; do not fill in)
1. Native tap-vs-hold handling of `InputDeviceButtonData.TapActions/HoldActions`: when the tap action fires relative to
   `ButtonHoldEventTime` 0.35 s (on release? suppressed after a hold?). Only the data and the 0.35 value were read.
2. Where `WillowPawn.bWasLastDamageACriticalHit` is set True. TakeDamage resets it; no native setter was found (scan of
   `+0x830` / mask 0x10000000).
3. How `SkillDefinition.InitialDuration` seeds `Skill.Duration`/`DurationBaseValue`, and the code that evaluates
   `AttributeInitializationDefinition.ValueFormula`. "35 + 2 × grade" comes from the property names, not from code.
4. The net-role and duplication of the low-health tick (server and owning client); BPD replication handling inside the
   kernel (`0xd04320`: bEnabled, MaxTriggerCount, ReTriggerDelay, bReplicate).
5. `RespawnPA` non-authority branch and exact jump targets; the `PA.SetInstanceData` 'MySupportDrone' break target;
   `GetInstanceData` head (partial decodes).
6. The step inside `Behavior_SpawnFromPopulationSystem` that turns `SavedReferenceName` into `SetInstanceData` (native,
   present in BL2 too; not re-read here).
7. What sets `WillowAIPawn.PlayerMaster` (required for Wolf's `OnCriticalHitPawn` and for the minion-kill routing).
8. The HUD flag at `[[movie+0x490]+0x88] & 8` (owner object unidentified; WillowGFxMovie3D layout is +0xc off).
9. The native loop at 0x00f52707 that calls `eventTearOff` on owned actors of class 0x19a0ce0 (class unidentified).
10. Value of `HunterKiller.Des_ScrambleTimeReturn` (it has a ValueName only; the value is set elsewhere).

## Scratch tools (re_events/)
`nd.py` (disasm + UTF-16 literals), `fn.py` (whole function), `strs.py` (string + xrefs), `anyref.py` (abs/rel32 refs),
`dref.py`, `dispscan.py` (all `[reg+disp]` users), `vcall.py` (vtable-offset call sites), `vt.py` / `slotof.py`
(registrar → vtable/slot), `fnameof.py` (FName global → string), `layout.py` (C++ field offsets),
`sch.py` / `propgrep.py` (schema), `scr.py` / `memoff.py` (script with serialized and memory offsets), `xscript.py` (script callers),
`evvars.py` / `tailvals.py` (BPD event OutputVariables and variable values), `namerefs.py` / `namescan*.py`.
