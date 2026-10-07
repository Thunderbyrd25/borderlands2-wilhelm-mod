# Wilhelm's drone skills: what TPS does, what BL2 runs, and what drones.py emulates

READ-ONLY audit (2026-10-06). Sources:
- TPS: `GD_Enforcer_Streaming_SF.upk` (cooked TPS dir). TPS `Startup.upk` was used for the grade attributes and Cooldown_Drone.
- BL2: the built carrier `work/build/carrier/GD_Enforcer_Streaming_SF.upk` (sha1 d986bc74…). `final/` ships a customs-pass copy with the same size and a different sha1.
- Engines: BL2 and TPS executables, read through `tools/disasm.py` and willow.native.
- Script: TPS PersonalAssistActionSkill bytecode in `work/reports/tps_personalassist_script*.txt`, plus a brute-force decode (scratch `re_skills/bcbrute2.py`).

Scratch tools and dumps are in `…/scratchpad/re_skills/`:
- `skdump.py`: a compact SkillDefinition dump.
- `bpdfull.py`: a flat BPD listing that also decodes the native-tail variable values (bpd_tail layout, including BVAR_Attribute contents).
- `refscan.py`, `vt2.py`, `enums.py`.

Numbers below are cooked values. Where a value comes from arithmetic, the formula is cited.

## 0. Cross-cutting findings (read these first)

### 0.1 TARGET_Pets works natively in BL2, but Wolf is not a "pet" today
TARGET_Pets drives six of these skills: Afterburner E0, Fire Support E2, Rolling Thunder E0, Suppression E0, Venom Bolts E0/E1, and EmergencyResponse_Active E4.

- **The enum matches.** `SkillDefinition.EEffectTarget` has TARGET_Pets = 5 in both games. BL2 lacks only TPS's TARGET_Allies_ExcludeSelf (6), and none of these skills uses it.
- **BL2 already ships TARGET_Pets data.** Gaige's skills use it on Deathtrap, for example AnnoyedAndroid E0 AirSpeed (TARGET_Pets) and PotentAsAPony E1, both in DLC/Tulip `GD_Tulip_Mechro_Streaming_SF`.
- **How BL2 gathers TARGET_Pets targets:**
  1. `USkill::execGetAttributeContexts` (0x012b0650) calls sub_00ff6710.
  2. That calls sub_00ff3360. There, `cmp byte [effect+8],5` (EffectTarget==TARGET_Pets) leads to `call 0x00fdb920`.
  3. sub_00fdb920 calls `pawn->vtable[+0x724]` = GetPetActors. AWillowPawn/AWillowPlayerPawnexecGetPetActors is at 0x012966f0.
  4. The BL2 AWillowPlayerPawn implementation sits in vtable 0x018734f0, slot +0x724 → **0x0117a7a0**. It reads `[pawn+0xcb8]` = **WillowPawn.MyActionSkill** (computed layout) and calls its instance-data getter with the FName **"Pet"** (UTF-16 string at 0x01872bf8). It keeps the object entries (type byte 6).
- **TPS does the same.** Its implementation is 0x010a4060: `[pawn+0xdf0]` = MyActionSkill (TPS layout), FName "Pet" at 0x0174d280.
- **Who answers "Pet" in each game:**
  - TPS `PersonalAssistActionSkill.GetInstanceData`: `case 'Pet': case 'PersonalAssistant':` returns `{Type 6, Object = PersonalAssistant}` (Wolf).
  - BL2 `DeathtrapActionSkill.GetInstanceData`: `case 'Pet': case 'DeathTrap':` returns `{Type 6, Object = DeathTrap}`.
- **Our host leaves `DeathTrap = None`** (PROGRESS 2026-10-05 00:10 and 13:47; the spawner saves "MyPersonalAssistant"). So in BL2 today **no TARGET_Pets effect reaches Wolf**. The six effects listed above are dead.
- **TPS wiring and its BL2 equivalent:**
  - TPS `SetInstanceData('PersonalAssistant', X)` does three things: `PersonalAssistant = WillowAIPawn(X)`, `PersonalAssistant.PlayerMasterPRI = MyWillowPC.PRI`, `PawnAllegiance.SetParent(MyWillowPawn, PA)`. It then applies a stored WantedTargetLock.
  - BL2 `DeathtrapActionSkill.SetInstanceData('DeathTrap', X)` does the same three things (bytecode, bcbrute2).
- **Recreate exactly (one rule):** after Wolf spawns, call the host's `SetInstanceData` with DatumName `DeathTrap` and Wolf as the object. That gives TARGET_Pets, PlayerMasterPRI and allegiance through BL2's own code.
- **Guard needed: BL2's Deathtrap tick ends the skill when the pet dies.**
  - BL2 `DeathtrapActionSkill.OnActionSkillTick` (authority): `DeathTrap != None && DeathTrap.IsDead()` → `MyWillowPC.ServerDeactivateSkill(GetActionSkill())`. TPS has no such rule.
  - TPS `OnActionSkillTick` calls `RespawnPA()` when `!ScrambleActive() && IsLowEnoughToDie()`.
  - IsLowEnoughToDie = `PA == None || PA.IsDead() || PA.GetHealth() <=` **2.0** (partial decode, native#178).
  - RespawnPA calls DeactivateWolf, which sets `PersonalAssistant = None`.
  - So clear `DeathTrap` (TPS: PersonalAssistant = None) as soon as Wolf's health ≤ 2.0, before BL2's IsDead test sees him.
- **Context refresh.** `Default__SkillDefinition` sets `bAutoUpdateContexts=True` and `SkillEffectUpdateIterval=0.5` in both games. Its native use is UNREAD.
- **Side effects in BL2 once DeathTrap is set:**
  - BL2 `DeathtrapActionSkill.OnActionSkillStarted` gives the pet `AddTarget(TheTargetPawn).BonusPriority += 10` and `NotifyAttackedBy`. TPS gives `BonusPriority = 100` plus `SetScriptedTarget` (§3.4).
  - It also calls TryToShareShields, and StartActionSkillActiveAbility calls TryToActivateMedicBeam (Gaige's medic beam). The gating of both was not read.

### 0.2 Effect arithmetic (applies to every number below; BL2 engine runs the carrier data)
- **Effect value.** `USkill::execCalculateModifierValue` (0x012b0740) calls sub_00fd17c0. That is the same function as the card arithmetic in ../bl2tps FACTS 1219:
  - value = `BaseModifierValue + PerGradeUpgrade × ((Grade − GradeToStartApplyingEffect) / max(Interval,1))` + the best BonusUpgradeList entry.
  - If grade < start, the value is 0.
- **AttributeInitializationData evaluation** (BL2 0x00cedaf0):
  1. v = BaseValueConstant; if BaseValueAttribute resolves a context, v = that attribute's value (it replaces the constant).
  2. If there is an InitializationDefinition, combine by BaseValueMode: 0 replace, 1 v+init, 2 v×init, 3 init−v.
  3. Multiply by BaseValueScaleConstant.
- **ValueFormula** (0x00ce0570) = `(Level^Power + Offset) × Multiplier`.
- **Modifier types.** MT_Scale values are summed into (1 + Σ). Two Scale effects on one attribute are additive, not multiplicative.

### 0.3 Wolf's cooked AI graph and bolt graphs run in BL2
- `bpdfull` diff TPS vs carrier of `GD_Cork_PersonalAssistant.AI.WillowAIDef_PersonalAssistant.AIBehaviorProviderDefinition_1` shows only these changes:
  - Stubs: CallFunction ScrambleRespawn, GetPlayerStat/IncrementPlayerStat/UnlockAchievement, OzBehavior_TeleportDoppel.
  - Repoints: Init_EnemyNonWeaponDamage and HealthMinValue now point to real `_TPSw` copies.
  - Cosmetic remaps.
- AirPower_Projectile(_Corrosive) and Projectile_OmegaStrike(_Child) graphs: only cosmetic differences.
- Wolf's own AI attack fired 10× in launch 15 (PROGRESS 2026-10-05 20:45).
- The skill checks in this graph are SkillExpressionEvaluators on the instance data "PlayerMaster" (Wolf.PlayerMaster). BL2 has that class.

### 0.4 Saint's TPS objects do not exist in BL2
Saint's TPS object is OzSupportDrone / IO_SupportDrone. In the carrier, its BPD, Anim_Overcharge/Anim_ZeroHour, ZeroHour_HealingZone(_InitialFire) and Energize_Projectile are all 12-byte ObjectReferencer stubs.

These TPS classes are also missing from BL2's schema: OzBehavior_ActorList, OzBehavior_Freeze, OzBehavior_ArrayAt, OzShieldStateExpressionEvaluator, PersonalAssistActionSkill.

The action-skill graph (DeathtrapActionSkill.BehaviorProviderDefinition = ActionSkill_AirPower.BPD_0) runs. For example, "cooked heal … Skill_SupportDroneHealthRegen is active" was logged at +2 s in `work/logs/20261005_222454/wilhelm.log`.

### 0.5 No drone skill has ever been exercised in game
Every activation in the last launch logs `grades {}` (`work/logs/20261005_222454/wilhelm.log`). Nothing below is measured at runtime. Each conclusion is data or engine code only.

---

## 1. Skill_AirPower (the action skill itself: duration and cooldown)

**TPS mechanism** (`GD_Enforcer_Skills.ActionSkill.Skill_AirPower`, SKILL_TYPE_Action, DURATION_Timed):
- **No InitialDuration** is set, so it is 0. Default__SkillDefinition has none either.
- **Effects:**
  - E0: ActiveSkillCooldownConsumptionRate MT_PreAdd −1, TARGET_Self (the cooldown does not run while the skill is active).
  - E2: **D_Attributes.SkillAttributes.SkillDuration MT_PostAdd {c=35, init=Init_AuxillaryTanks_DurationCalc}**. The init is BASEVALUE_InitializationDefAddsToBaseValue with ValueFormula Multiplier=Att_AuxillaryTanks_DurationPerLvl (BaseValue 2.0), Level=SkillGradeModifiers.AuxillaryTanks (= the live AuxillaryTanks Skill.Grade on the PC, TPS Startup).
  - Result: **duration = 35 + 2×AuxTanks grade (s)**.
  - E3: SkillDuration_UI +35 (UI only). E1 (Cooldown_Drone) and E4 (BaseHealingRate) are TARGET_None display rows.
- Cooldown_Drone is a DesignerAttribute with BaseValue **42.0** (TPS Startup).
- **Constraints:** WeaponActionAvailable (on activation), OnFootOrRidingInBack, and HealthState healthy|injured.
- **Host:** `ActionSkill_AirPower` is a PersonalAssistActionSkill with MinimumDuration 0.5.
- **Early deactivation is blocked** while `bWaitingForReactivation` or during the first 3 s: `UpdateBlockDeactivate: bBlockDeactivate = bWaitingForReactivation || (GRI.ElapsedTime − TimeStarted) < 3`.

**BL2 status:**
- The carrier Skill_AirPower adds **InitialDuration 20.0**. PROGRESS 00:10 calls it "TPS published value, not in data".
- E2 is kept, on the `D_Attributes_TPSw.SkillAttributes.SkillDuration` copy (SkillAttributeContextResolver + ObjectProperty Duration).
- So the live Duration = 20 + 35 + 2g. **Measured 55.0** at grade 0 (FACTS [hud] 73).
- The native clock never ends the skill on this host (launch 13).

**drones.py today:**
- `drones_duration_base 20.0`, with its own clock and watchdog.
- Auxiliary Tanks adds 2g through `_extend`, both to that clock and to the live Duration.
- 20 is invented. TPS is 35.

**Verdict: RECREATE (only the end rule).** BL2 needs the mod to end the skill. End it at `StartTime + live Skill.Duration` and remove the build's InitialDuration 20, so that Duration = 35 + 2g + Laser Guided additions (§3.4) + Scramble's StartTime shift (§3.5). Delete `drones_duration_base` and the `auxtanks_per_grade` extension.

## 2. Saint skills (Dreadnought tree) and the support drone

### 2.1 Auxiliary Tanks (`Dreadnought.AuxillaryTanks`, MaxGrade 5)
**TPS:**
- E0 None {c=1, attr=Att_AuxillaryTanks_DurationPerLvl} is a display row.
- E1 ActiveSkillCooldownConsumptionRate MT_Scale, base 0, perGrade 0.03, start 0 → **+3 %·g cooldown rate**, TARGET_Self.
- Duration +2 s/grade comes through Skill_AirPower E2 (§1).
- Constraint OnFootOrRidingInBack. BPD_12 is empty. DamageEvents SDE_DamagedByEnemy has no handler.

**BL2:** E1 points to BL2 Startup's own `D_Attributes.ActiveSkillCooldownResource.ActiveSkillCooldownConsumptionRate` (native). The duration part is native too: `GD_EnforcerClassMods.SkillGradeModifiers.AuxillaryTanks` lives in Wilhelm_Startup_SF.

**drones.py:** `_extend(2g)` at start, which double-counts in the live Duration. Its own clock is the only thing that makes the +2g effective today.

**Verdict: KEEP-NATIVE.** Delete the `_extend` call once §1 reads the live Duration.

### 2.2 Skill_SupportDroneHealthRegen (Saint's heal; base of Energize's heal part)
**TPS:**
- **Activation:** OnActionSkillActivated → RemoteCustomEvent ServerActionKillActivated → **+1.5 s** `[18] Behavior_ActivateSkill_1` (instigator only).
- E0 HealthPassiveRegenerationRate MT_PostAdd Init_SupportDrone_HealingRate = `HealthMaxValue_Player × Att_SupportDrone_BaseHealingRate`. The base is 0.025; Energize adds +0.006g. So **(2.5 + 0.6·g) % max HP/s**, to Wilhelm only.
- **Constraints** (SKILL_Paused): HealthStateExpressionEvaluator_1 {bUsePercentage, 1.0} and _0 {bHealthy, 1.0}. It pauses at full health and while not healthy.
- **BPD:** FireBeam Eye→SnapZoom (FireMode_ProbeShared_Shield, DmgType_Healing_Impact_NoDoT) on activate/resume, DestroyBeams on pause/deactivate, plus dialog.
- **Deactivated by:** ServerDestroySupportDrone `[25]`, fired from OnActionSkillDeactivated `[1]`.

**BL2:**
- The skill and its activation `[18]` are intact; measured active at +2 s.
- Its BPD (beam) is a stub.
- The trigger `[1] Behavior_RemoteCustomEvent_0` is a stub ("DestroySupportDrone"), so the mod deactivates the skill.

**drones.py:**
- `_saint_effects` stands down while the cooked skill is active. That is correct.
- It still heals friends within 3000 uu. TPS heals only the instigator, so that part is invented.
- It keeps a fallback heal with the same numbers.

**Verdict: KEEP-NATIVE.** Delete the friend heal and the fallback heal. Keep the mod's end-of-skill deactivation for as long as the "DestroySupportDrone" stub stays.

### 2.3 Energize (`Dreadnought.Energize`, MaxGrade 5; plus `Energize_TargetRegen` and `Energize_SupportDroneActive`)
**TPS effects:**
- E0 Att_SupportDrone_BaseHealingRate PostAdd 0.006g (start 1), TARGET_Self.
- E1 Att_Energize_ShieldRegenMultiplier PostAdd **0.24g** (start 0).
- E2 None 0.08g, a display row.
- BPD: OnActivated/OnDeactivated toggles Energize_SupportDroneActive. That skill has no effects; its constraint is Skill_AirPower active.

**TPS pulse driver = Saint's IO graph** (`GD_SupportDrone.InteractiveObject.IO_SupportDrone.BehaviorProviderDefinition_0`):
1. OnBehaviorSequenceEnabled → CoordinatedEffect Digistruct_In_Saint.
2. **+0.5 s:** Conditional(SkillExpressionEvaluator Energize on MyOwner) → ModifyTimer **6.0**.
3. TIMEREVENT_Timer3Elapsed → ModifyTimer **4.0** (re-arm) and OzBehavior_ActorList_0.
4. The actor list: BaseClass WillowPlayerPawn, **SearchRadius 3000**. Condition = (ShieldMaxValue > 0) AND OzShieldState{bDamagedShields} AND Allegiance_Player.
5. Per actor: AddInstanceData MyEnergizer, **ActivateSkill Energize_TargetRegen** (context MyInstigator), PS_Energize_Flash@FX_Eye, and the Energize_Zap sound.

So the first pulse comes ≈6.5 s after Saint spawns, then one every 4.0 s, to every player (Wilhelm and friends) within 3000 uu whose shield is not full.

**OzShieldStateExpressionEvaluator** (TPS vtable+0x11c = 0x00e94ef0) returns true when any of these holds:
- bShields and cur ≥ max;
- bDamagedShields and max > cur;
- bUsePercentage and ShieldPercentage > cur/max.

For Energize only bDamagedShields is set; ShieldPercentage 0.5 is unused.

**Energize_TargetRegen:**
- DURATION_Timed **0.33 s**.
- E0 ShieldPassiveRegenerationRate PostAdd Init_Energize_ShieldRegenRate = `target ShieldMaxValue × Att_Energize_ShieldRegenMultiplier_Target`.
- BPD OnActivated **+0.01 s**: SimpleMath writes target `Att_Energize_ShieldRegenMultiplier_Target` = the energizer's `Att_Energize_ShieldRegenMultiplier` (0.24g).
- The rest is Energize_Projectile homing at 3000 (cosmetic) and the Shield_Boost sound.
- Net effect ≈ 0.24g × max shield/s for 0.33 s ≈ **7.9 %·g of max shield per pulse**. The card's E2 shows 0.08g.

**BL2:** IO_SupportDrone and its BPD are stubs (no OzSupportDrone class). Energize_TargetRegen is a real skill on BL2 attributes, but its BPD is a stub. `_Target` would never be set, so activating it natively gives 0.

**drones.py:**
- Every 4 s, starting at +1 s, it does `SetShieldStrength(cur + 0.08g×max)` instantly.
- It covers the player plus friends within 3000.
- The number matches the display. The timing differs (TPS: first pulse ≈6.5 s after Saint spawns). It is also an instant set, not TPS's regen skill.

**Verdict: RECREATE the driver.**
- Timer: 6.0 s after Saint spawn +0.5 s, then every 4.0 s.
- Selection: WillowPlayerPawn within 3000, Allegiance_Player, ShieldMax > 0, shield < max.
- Per target: set its `Att_Energize_ShieldRegenMultiplier_Target` to Wilhelm's `Att_Energize_ShieldRegenMultiplier`, then ActivateSkill TPS's **Energize_TargetRegen** on it.
- Delete SetShieldStrength.

### 2.4 Fortify (`Dreadnought.Fortify`, MaxGrade 5; `Fortify_Active`)
**TPS:**
- Effects, all TARGET_Self:
  - E0 HealthMaxValue MT_Scale 0.03g;
  - E1 None 0.03g (display);
  - E2 Att_Fortify_DamageBonus PostAdd **0.04g**.
- BPD: OnActivated/OnDeactivated toggles **Fortify_Active**.
- Fortify_Active:
  - Effects: WeaponDamage and WeaponDamage_Offhand MT_Scale by Att_Fortify_DamageBonus.
  - Constraints: OnFootOrRidingInBack and **SkillExpressionEvaluator(Skill_AirPower)**, fail SKILL_Paused. It applies only while the action skill runs.
- Fortify also raises Wolf's health:
  - `Init_DroneHealth` = (Att_TotalHealthBonusFromSkills + 1) × Init_EnemyHealth.
  - Att_TotalHealthBonusFromSkills = SimpleMathValueResolver Add (enum default 0) of ManandMachine×0.05 and **Fortify×0.03**.

**BL2:** Fortify, Fortify_Active and both BPDs are the same as TPS. The Wolf health chain is carried, with grade attributes GD_EnforcerClassMods.*. All native. The context Wolf resolves the grades on is UNREAD.

**drones.py:** +0.04g of the player's hit damage as an extra hit while Saint is out. This **doubles** Fortify_Active.

**Verdict: KEEP-NATIVE** (delete).

### 2.5 Overcharge (`Dreadnought.Overcharge`, MaxGrade 1; `Overcharge_Active`)
**TPS:**
- Passive E0–E4 are designer-attribute and display rows.
- **Overcharge_Active** (10 s): PlayerCurrentWeaponAmmoRegenerationMultiplier PostAdd **10**; FootSpeed MT_Scale **0.5**; WeaponReloadSpeed(+Offhand) MT_Scale **−0.75**; WeaponFireInterval(+Offhand) MT_Scale **−0.75**. All TARGET_Self. Its BPD is screen particle and 3rd-person FX.
- **Activation** (action-skill graph):
  1. ServerActionKillActivated **+1.2 s** → Conditional_2 (Overcharge on Instigator).
  2. out1 **+1.3 s** → OzBehavior_ActorList_0: WillowPlayerPawn, **SearchRadius 3000**, bSkipTraceTest, no condition.
  3. Per player: DeactivateSkill + ActivateSkill **Overcharge_Active** (context MyInstigator), "Overcharging teammates".
  4. Then out255 → Saint SpecialMove Anim_Overcharge (AnimSequence `Overcharge` 1.4667 s).
  5. out0 → Deactivate + Activate Overcharge_Active on the instigator.
  6. Also out1 → the start-overcharge dialog.
- Saint IO: +1.3 s after he spawns, Conditional(Overcharge) plays PS_Overcharge_Nova ×2 and a sound (cosmetic).

**BL2:**
- Overcharge_Active is real, on BL2 Startup attributes.
- The chain is broken. `[59]` ActorList is a stub ("ActorList") and `[7]` SpecialMove is None (nulled).
- Whether the stub fires out255, and whether a None special move fires out0, is UNREAD. In practice nobody gets Overcharge natively, and it was never measured.

**drones.py:** Overcharge_Active on the player only, at +1.3 s, with no prior Deactivate and no friends. If the native chain ever fires too, two instances stack (../bl2tps FACTS 875).

**Verdict: RECREATE.**
- At **+2.5 s** after activation (1.2 + 1.3), DeactivateSkill then ActivateSkill **Overcharge_Active** on every WillowPlayerPawn within 3000 uu, Wilhelm included, with no trace.
- Then the same on Wilhelm again, after Saint's special move. Whether that fires at the move's start or its end (≤1.47 s later) is UNREAD.

### 2.6 Zero Hour (`Dreadnought.ZeroHour`, MaxGrade 1; `ZeroHour_TargetRegen`)
**TPS:**
- E0 None c=12 (display duration). E1 TARGET_None display with Att_ZeroHour_HealthRegen (constant **0.08**).
- **Trigger chain:**
  1. OnActionSkillDeactivated → ServerDestroySupportDrone → DeactivateSkill Skill_SupportDroneHealthRegen → Conditional_0 (ZeroHour on Instigator).
  2. out1 → Saint SpecialMove **Anim_ZeroHour** (anim 1.4667 s). out2 → digistruct and Destroy Saint.
- **Anim_ZeroHour.BPD_1:**
  - OnServerStart → dialog.
  - **OnServerStop** → PS_ZeroHour_Explosion → Behavior_Trace (context MyOwner = the player, TraceEnd None) → HitLocation → ZeroHour_HealingZone_InitialFire (straight up, speed 1500, life 3; cosmetic) → **ZeroHour_HealingZone at HitLocation** (bLocationIsAbsolute) → sound → Destroy Saint.
  - The description says "Healing Zone underneath you".
- **ZeroHour_HealingZone** (MaxLifespan **12.0**):
  - OnSpawn → ChangeAllegiance Player → **Metronome TickInterval 0.5**.
  - Each tick → OzBehavior_ActorList_70 (WillowPlayerPawn, **SearchRadius 450**, Allegiance_Player) → DeactivateSkill + ActivateSkill **ZeroHour_TargetRegen** (context MyInstigator).
- **ZeroHour_TargetRegen** (1.0 s timed): HealthPassiveRegenerationRate PostAdd Init_ZeroHour_HealthRegen_Calc = `0.08 × HealthMaxValue_Player`. That is **8 % max HP/s** while within 450 uu, and it lingers ≤1 s after leaving.

**BL2:** ZeroHour_TargetRegen is real (BL2 attributes; empty BPD, same as TPS). Everything around it is stubbed or nulled: the zone, InitialFire, Anim_ZeroHour and its BPD, SpecialMove_12, and the DestroySupportDrone trigger.

**drones.py:**
- Zone at the player's position at the skill end, 12 s, r 450: these match TPS.
- Healing is `0.015 × grade` max HP/s through SetHealth, marked "APPROXIMATED". This is **wrong**: TPS is 0.08/s, and MaxGrade is 1.

**Verdict: RECREATE with TPS numbers.**
- At the skill end (+1.47 s for Saint's move), place a zone at the player's ground point.
- Every 0.5 s for 12 s, for every player within 450 uu: Deactivate+Activate TPS's **ZeroHour_TargetRegen**, instigated by Wilhelm.
- Delete the SetHealth heal.

## 3. Wolf skills (Hunter-Killer tree)

### 3.1 Kill Switch (`HunterKiller.KillSwitch`, MaxGrade 1; no effects, empty BPD)
**TPS (all cooked in Wolf's AI graph, plus the PA script):**
- **On spawn:** Wolf AI `Default.OnSpawned` → `[11] Conditional_4` (KillSwitch on PlayerMaster).
  - true → `[5]` SimpleMath 1.0 → Wolf's **D_Attributes.HealthResourcePool.HealthMinValue = 1.0** (ResourcePool.MinValue) → `[12]` SetAIFlag **KamaziActive=True**.
  - false → `[1]` KamaziActive=False.
- **Trigger (PA script):** OnActionSkillTick calls RespawnPA when Wolf `GetHealth() <= 2.0` (or he is dead or None). PersonalAssistActionSkill.OnActionSkillEnded also calls **DeactivateWolf**.
  - DeactivateWolf fires the BPD event OnWolfDeactivate → `[5]` HealthState{bHealthy} on MyPersonalAssistant.
  - Healthy → `[0]` OzBehavior_Freeze ThawPawn → `[51]` SetAIFlag **GD_Cork_PersonalAssistant.Flags.Desummon = True** on Wolf. Not healthy → `[47]` CallFunction ScrambleRespawn.
  - Wolf's own CheckDespawn also sets Desummon when the action skill is not running (ActionSkillState{bIsRunning} on PlayerMaster, re-checked every 5 s).
- **AI tree response:** Priority node 2, child 4 (`FlagExpressionEvaluator_292` Desummon IsTrue) → child 5 when KamaziActive: **Action_FlyAnimAttack_125**. Its settings: Anim_PersonalAssistant_Kamazi, AimType_FollowTarget, VisionAngle 360, Range min 0, TimedReset 3.
- **Its AISeqOp_Action:**
  - out0 → dialog, Stance_Kamikaze → eye glow 4.
  - **`[60]` Delay 3.0 → `[58]` Behavior_CauseDamage_48**: DamageFormula **16 × Init_EnemyNonWeaponDamage** (context Wolf), **RadiusFormula 1000**, DmgType_Explosive_Impact, ExplosiveImpactNormal512, bInflictRadiusDamage, **bDisableRadiusDamageFalloff**, InstigatorSelfDamageScale 0, StatusEffectChance 0.
  - Then gibs → explosion sound → CompareObject(PaintTarget) → (DeactivateSkill LaserGuided_Target on PaintTarget) → CallFunction ScrambleRespawn → Rolling Thunder stacks := 0 → Destroy.
  - out2 → CauseDamage at once.
- Without Kill Switch, child 7 runs: PlayCustomAnimation Anim_PersonalAssistant_Desummon plus AIHold Unsummoned → ScrambleRespawn → Destroy.

**BL2:**
- The Wolf graph and tree are intact. HealthMinValue points to the `D_Attributes_TPSw.HealthResourcePool.HealthMinValue` copy (ResourcePoolAttributeDefinition, D_Resources.Health, MinValue). BL2's ResourcePool.MinValue is a FloatAttributeProperty. Whether BL2's damage clamps to it is UNREAD.
- Init_EnemyNonWeaponDamage is a real `_TPSw` copy.
- The trigger is dead: OnWolfDeactivate is TPS-native, OzBehavior_Freeze is a stub, and the mod retires Wolf at the skill end before his CheckDespawn fires.

**drones.py:**
- `_kill_switch`: instant blast at Wolf's spot on his death or at the skill end, radius 1000, 16× init on Wolf (else the player). The numbers match.
- It has no dive and no 3 s delay. It also fires on Wolf's "death", but TPS Wolf cannot die with Kill Switch.

**Verdict: RECREATE only the trigger (TPS DeactivateWolf).**
- When Wolf health ≤ 2.0, or at the skill end, set AIFlag Desummon=True on him.
- Do not retire him: his own graph dives, explodes and destroys him.
- Delete the `_kill_switch` blast.

### 3.2 Omega Strike (`HunterKiller.OmegaStrike`, MaxGrade 1; no effects, empty BPD)
**TPS — in Wolf's attack AISeqOp_Action:**
1. Switch_EyeCharge → +1 s **Metronome** (MaxTickCount **5**, TickInterval = **Att_CombatDrone_FireDelay** on Wolf, base 1.25).
2. Each tick, if Desummon is False: choose the bolt (§3.10) → AIThrowProjectileAtTarget (Speed 2500, PredictDistMax 5000, FX_Eye) → `[37]` Conditional_305 (**OmegaStrike** on PlayerMaster).
3. → `[12]` CompareBool(**OmegaStrikeOnCD**, a local BVAR_Bool, initially 0); the False branch runs:
   - `[22]` SpawnProjectile **Projectile_OmegaStrike ×4** (NumProjectilesFormula 4, DIRECTION_StraightUp, cone 2/2);
   - `[61]` OmegaStrikeOnCD = True → `[53]` **Delay 4.8** → `[24]` = False;
   - dialog.

**The projectiles:**
- **Projectile_OmegaStrike:** speed 650, Damage **2 × Init_PlayerVehicleProjectileDamage**, DamageRadius 600, life 8. Its graph: timer → detonate → spawn **Projectile_OmegaStrike_Child** (direction from a BinaryMath) plus an Explode (radius 64, Explosion_ExplosiveMaster_Loader_RPG, DmgSource_Rocket).
- **Projectile_OmegaStrike_Child:** speed 3500, Damage **2 × Init_ProjectileDamage**, radius 300. Its Explode radius is ProjectileDamageRadius × 1.2.

PersonalAssistActionSkill.OnActionSkillStarted also paints the reticle target when Omega Strike is active (§3.4).

**BL2:** All of it is intact: graph, both projectiles, both graphs, `GD_PlayerVehicleShared_TPSw…Init_PlayerVehicleProjectileDamage`. Wolf's AI fires in BL2.

**drones.py:** every 8 s, a direct 600-uu blast of 2× vehicle init on the painted or nearest enemy. The period, shape and target are invented, and it **doubles** the native strike.

**Verdict: KEEP-NATIVE** (delete).

### 3.3 Rolling Thunder (`HunterKiller.RollingThunder`, MaxGrade 5; `RollingThunder_Stacks`)
**TPS:**
- E0 **Att_RollingThunder_StackDamage PreAdd 0.02g, TARGET_Pets**. E1 None c=5 is the display interval.
- BPD toggles RollingThunder_Stacks: a HUD tracker with CustomStackCount = Att_Global_RollingThunder_Stacks, constraints stacks > 0 and action skill running.
- **Stacks are built in Wolf's AI** `Default`:
  1. OnSpawned → Conditional_3 (RollingThunder on PlayerMaster) → ModifyTimer **5.0**.
  2. TIMEREVENT_Timer2Elapsed → SimpleMath_6 (Add, the enum default) **Stacks = 1 + Stacks** → ModifyTimer 5.0 (loop).
  - **There is no cap in the data.**
  - Stacks reset to 0 on Wolf's destroy path (AI `[2]`).
  - Att_Global_RollingThunder_Stacks is **DASCOPE_Global** (the enum default).
- **Damage, in the bolt** (`AirPower_Projectile.BPD_0` OnSpawn):
  - `Init_RollingThunder` on Owner (Wolf) = StackDamage × Stacks (ValueFormula).
  - If > 0: base = Init_ProjectileDamage×1.5 × (1 + Init_RollingThunder). Otherwise base = Init_ProjectileDamage×1.5.
  - TotalDamage = base × (1 + Att_FireSupport_DroneBonusDamage). Radius 256, no falloff, DmgType_Normal.
  - The "+1" is BinaryMath var #9 over ConsolidatedLinkedVariables[9,10] = (Init_RollingThunder, 1.0). Its op code 0x1e8482 is inferred to be Add, not decoded.

**BL2:** The graphs are intact. StackDamage needs TARGET_Pets (§0.1), so it is 0 today and the multiplier is 1.

**drones.py:** its own stack counter every 5 s from the skill start (TPS counts from Wolf's spawn). It caps at 10 (invented) and adds a bonus hit of 0.02g×stacks.

**Verdict: KEEP-NATIVE** once the pet link (§0.1) is recreated. Delete the emulation.

### 3.4 Laser Guided (`HunterKiller.LaserGuided`, MaxGrade 1; `LaserGuided_Target`)
**TPS passive:** E0 Att_LaserGuided_AdditionalDamage TARGET_None (display 0.25). E1 None (display Att_LaserGuided_AdditionalTime **5.0**).

**Painting, in the PA script:**
- `OnActionSkillStarted` calls `SetAutoAimTarget(TheTargetPawn)` if `(bSetTheTargetActionSkillStarted && IsSkillActive(LaserGuided)) || IsSkillActive(OmegaStrike)`.
- `StartActionSkillActiveAbility` (the press while active) calls `SetAutoAimTarget(TheTargetPawn)` if LaserGuided is active.

**SetAutoAimTarget:**
- If Wolf is low/None or the skill wants to deactivate: keep the target as WantedTargetLock, applied in SetInstanceData('PersonalAssistant').
- If it is the same target: return.
- Old TargetLock:
  1. `GRI.InitNPCEnemy(false)`;
  2. **OnTargetRemoved** (BPD: DeactivateSkill LaserGuided_Target, context = the target);
  3. Wolf `AIComponent.ForceRemoveTarget`.
- New target (unless friendly-fire-immune):
  1. `InitNPCEnemy(true)`;
  2. **OnTargetAquired** (BPD `[10]→[13]`: **ActivateSkill LaserGuided_Target with Context = the target**; PaintingPlayer instance data; dialog with a 7 s cooldown);
  3. Wolf `AIComponent.AddTarget(target).BonusPriority = TargetLocPriority` (Default 100.0);
  4. `SetScriptedTarget(target)`.
- OnActionSkillTick: a dead TargetLock → SetAutoAimTarget(None).

**LaserGuided_Target (on the enemy):**
- E0 **D_Attributes.DamageSourceModifiers.ReceivedAmplifyDamageModifier MT_Scale 0.25 TARGET_Self**. This is the enemy controller's `Controller.ReceivedAmplifyDamageModifier` (resolver: ControllerAttributeContextResolver).
- KillEvent SKE_KilledByEnemy "Killed" → Behavior_AttributeEffect_1 (`GD_Enforcer_Skills.Misc.SkillDuration_AirPower` = Controller → Skill_AirPower.Duration, MT_PostAdd **Att_LaserGuided_AdditionalTime 5.0**) = **+5 s to the action skill**.
- The rest is FX: PS_LaserGuided_Target@SnapZoom, FireBeam FireMode_TargetPainter, sounds.

**BL2:**
- LaserGuided_Target is real. E0 imports BL2 Startup's own attribute; Controller.ReceivedAmplifyDamageModifier exists in BL2 too.
- Its BPD (kill +5 s, beam) is a **stub**, and so is SkillDuration_AirPower.
- No PA script exists.

**drones.py:**
- `_paint` runs on start and on the second press, only with Laser Guided grade > 0 (TPS also paints on start with Omega Strike).
- It activates LaserGuided_Target through `SkillEffectManager.ActivateSkill(Definition, SkillInstigator=Wilhelm's PC, AdditionalSkillTarget=target)`. TPS activates it with the **enemy as context**. Which controller TARGET_Self resolves to in the mod's call is UNREAD. **Risk: the amplify may land on Wilhelm.**
- It adds +25 % bonus hits for player and Wolf damage. That **doubles** the native amplify once it lands on the enemy, and TPS applies the amplify to all sources.
- +5 s on a painted death through `_extend`: matches.
- `_focus` uses AddTarget + NotifyAttackedBy, without TPS's BonusPriority 100 and SetScriptedTarget.

**Verdict: RECREATE the SetAutoAimTarget logic.**
- Conditions and once-per-target behaviour as above.
- Activate TPS's own **LaserGuided_Target** on the enemy (as Behavior_ActivateSkill with context = the target) and deactivate it on the previous target.
- Wolf: AddTarget with BonusPriority 100 plus SetScriptedTarget.
- +5 s to the live Skill_AirPower Duration on the painted enemy's death.
- Delete the bonus-damage hits.

### 3.5 Scramble (`HunterKiller.Scramble`, MaxGrade 5)
**TPS value:** E0 **Des_ScrambleTimeReturn MT_PreAdd base 0.25, perGrade 0.05, start 0**, TARGET_Self. So value = **0.25 + 0.05·g** (g1 0.30 … g5 0.50).

**TPS script:**
- **RespawnPA** (authority, when Wolf IsLowEnoughToDie and !ScrambleActive):
  - If bWaitingForReactivation → return.
  - If bRespawnedThisActivation or bWantsDeactivate → DeactivateWolf, no respawn.
  - Else if **Scramble is active** → bWaitingForReactivation = true; DeactivateWolf; `MyWillowPC.AddActionSkillTime(Des_ScrambleTimeReturn.GetValue(PC))`.
  - Else → DeactivateWolf.
- **AddActionSkillTime(Percent)** is TPS-native: execAddActionSkillTime 0x01147ec0 → WillowPlayerController vtable 0x174a740 slot +0x70c = **0x01058c00**.
  - It acts on the live action Skill when Duration > 0 and SkillState == SKILL_Active.
  - Rule: `StartTime += Duration × min(Percent, clamp(PC.ActionSkillTime,0,1))`.
  - So the time returned is capped by the elapsed fraction.
- **Respawn:** the OnWolfDeactivate BPD (Wolf not healthy) or Wolf's AI destroy path → CallFunction **ScrambleRespawn**.
  - If bWaitingForReactivation && !bRespawnedThisActivation and !bWantsDeactivate: **OnWolfActivate** (Anim_ThrowDrones, +0.1 s Projectile_WolfSpawner → Wolf at the 0.3 s burst), then bRespawnedThisActivation = true.
  - **Once per activation.**

**BL2:** AddActionSkillTime does not exist (`disasm find` returns 0 matches in BL2). There is no PA script, and the CallFunction ScrambleRespawn nodes are stubs.

**drones.py:** respawns once on Wolf's death after 1.0 s (invented), and adds `(0.25 + 0.05(g−1)) × 20 s`. That is off by one grade step, uses the wrong base (20 instead of the live Duration), and has no elapsed-fraction cap.

**Verdict: RECREATE exactly as above.**
- Value = 0.25 + 0.05g, applied as `StartTime += Duration × min(value, elapsed fraction)`.
- Respawn through the cooked deploy (throw + spawner), with no extra delay, once per activation.

### 3.6 Fire Support (`HunterKiller.FireSupport`, MaxGrade 5)
**TPS:**
- E0/E1 WeaponDamage(+Offhand) MT_Scale 0.03g, TARGET_Self.
- E2 **Att_FireSupport_DroneBonusDamage PostAdd 0.05g, TARGET_Pets**. The bolt graphs read it on Owner (Wolf): TotalDamage × (1 + bonus), through BinaryMath var #5 = (var #3 attr, var #4 1.0).

**BL2:** E0/E1 are native. E2 needs the pet link.

**drones.py:** an extra hit of 0.05g × Wolf damage. Same number, but delivered as an extra hit, and it doubles once the pet link exists.

**Verdict: KEEP-NATIVE** after §0.1. Delete the emulation.

### 3.7 Afterburner (`HunterKiller.Afterburner`, MaxGrade 5)
**TPS:**
- E0 **Movement.AirSpeed MT_Scale 0.06g, TARGET_Pets**.
- E1 WeaponProjectileSpeedMultiplier 0.05g.
- E2 Offhand projectile speed (TPS-only attribute).
- E3/E4 reload −0.05g.
- BPD: instance-data switch AfterburnerJets. Wolf's stance graphs check Afterburner for jet FX.

**BL2:**
- E0 points to `D_Attributes_TPSw.Movement.AirSpeed` (PawnAttributeContextResolver + ObjectProperty AirSpeed; Pawn.AirSpeed is a FloatAttributeProperty in BL2). It needs the pet link.
- **E2 was dropped by the build.** E1/E3/E4 are native.

**drones.py:** `wolf.AirSpeed *= (1 + 0.06g)` once. The number matches, but it bypasses the attribute stack.

**Verdict: KEEP-NATIVE** after §0.1. Delete the emulation.

### 3.8 Suppression (`HunterKiller.Suppression`, SKILL_TYPE_Kill, MaxGrade 5)
**TPS:**
- Duration comes from `GD_Globals.General.Globals.KillSkillDurationsPerPlayers`: **7 / 8 / 9 / 10 s** for 1–4 players. BL2 Startup holds the same values. It is multiplied by `WillowPlayerController.KillSkillDurationMultiplier`.
- E0 **Att_CombatDrone_FireDelay MT_Scale −0.15g, TARGET_Pets**. Wolf's metronome tick = 1.25 × (1 + Σscales).
- E1/E2 WeaponFireInterval(+Offhand) −0.06g, TARGET_Self.

**BL2:** The kill-skill mechanism is native; BL2's Metal Storm, Onslaught and Quick Charge have the same shape. E1/E2 are native. E0 needs the pet link.

**drones.py:**
- 5 s duration ("ESTIMATE"; TPS is 7 s solo).
- Combines multiplicatively with Emergency Response (TPS sums the scales).
- Writes Wolf's base value directly.
- Adds an invented "fire-rate damage bonus" to Wolf's hits.

**Verdict: KEEP-NATIVE** after §0.1. Delete the emulation.

### 3.9 Emergency Response (`CyberCommando.EmergencyResponse`, MaxGrade 5; `_Active`)
**TPS:**
- Passive, all start 0, TARGET_Self:
  - E0 Att_EmergencyResponse_ReloadSpeed = −0.05 − 0.05g;
  - E1 Att_EmergencyResponse_FireRate = −0.05 − 0.05g;
  - E2 Att_EmergencyResponse_WolfFireRate = **−0.1g**;
  - E3 None c=15 (display).
- BPD: **OnShieldDepletedAfterBeingFull** → Deactivate + Activate **EmergencyResponse_Active** (DURATION_Timed **15.0**). OnDeactivated → deactivate.
- _Active:
  - WeaponReloadSpeed(+Offhand) and WeaponFireInterval(+Offhand) MT_Scale by the passive attributes;
  - **Att_CombatDrone_FireDelay MT_Scale by Att_EmergencyResponse_WolfFireRate, TARGET_Pets**.

**BL2:** Both BPDs are the same as TPS. BL2 fires the event natively: `USkillDefinition::execOnShieldDepletedAfterBeingFull` is at 0x0125ac20. The player part is native. The Wolf part needs the pet link.

**drones.py:**
- Triggers on any shield drop below 0.5 (not "after being full").
- 15 s duration (correct).
- Fire delay ×(1 − 0.1g) combined multiplicatively.
- Adds a damage bonus.

**Verdict: KEEP-NATIVE** after §0.1. Delete the emulation.

### 3.10 Venom Bolts (`HunterKiller.VenomBolts`, MaxGrade 5)
**TPS effects:**
- E0 **Att_VenomBolts_UseCorrosive PreAdd 1, TARGET_Pets**.
- E1 **Att_VenomBolts_CorrosiveChance PreAdd 0.10 + 0.05(g−1), TARGET_Pets**.
- E2/E3 corrode chance +0.02g and corrode damage +0.04g, TARGET_Self.

**TPS Wolf AI, per tick:**
1. `[46]` CompareFloat(UseCorrosive, 1.0): below 1 → AirPower_Projectile. At 1 or above → `[41]` Rand[0,1) → `[48]` CompareFloat(rand, CorrosiveChance).
2. If rand is below the chance → **AirPower_Projectile_Corrosive**; otherwise the normal bolt.

**The corrosive bolt:** TotalDamage = Init_ProjectileDamage×1.5 [×(1 + Init_RollingThunder) when > 0] × (1 + Fire Support). It uses DmgType_Corrosive_Impact, StatusEffectDamage = TotalDamage, chance 100, r 256, no falloff.

**BL2:** The graph is intact. E2/E3 are native. E0/E1 need the pet link.

**drones.py:**
- Writes Use/Chance as base values on Wolf. That works around the missing pet link and makes the cooked branch reachable. The chance formula matches.
- Adds a mod-side corrosive extra hit ×(4.7 − 1) until a cooked corrosive bolt is seen. **4.7 is invented**: it is the ratio of the editor placeholder constants (268.16 / 56.96) in the CauseDamage DamageFormula, which the linked TotalDamage variable overrides.

**Verdict: KEEP-NATIVE** after §0.1. Delete the extra hit, and delete the base-value writes once the pet link exists.

## 4. RetractDrones (recall and the cooldown refund)
**TPS:** RetractDrones is activated on **every** deactivation: OnActionSkillDeactivated → RemoteCustomEvent ServerActionKillDeactivated → `[41]` ActivateSkill.

The skill itself:
- DURATION_Timed **3.0**.
- E0 ActiveSkillCooldownConsumptionRate PostAdd **Att_DroneRetract_CooldownRefundRate × 0.4**.

Its BPD, OnActivated:
1. If D_Attributes.SkillAttributes.ActionSkillTime > −1: `RefundRate = (1 − ActionSkillTime) × Cooldown_Drone(42.0) × 0.45`.
2. Also `Skill_AirPower.StartTime −= 100` (D_Attributes.Skills.StartTime_Drones).
3. OnDeactivated sets RefundRate back to 0.

Total extra cooldown drained = 0.4 × RefundRate × 3 s = **0.54 × 42 × (1 − elapsed fraction) = 22.68 s × remaining fraction**. On a natural expiry the refund is 0.

**Recall input:**
- The generic `ActionSkill.OnActionSkillWantsToDeactivate` sets bWantsDeactivate. PersonalAssist's override first calls UpdateBlockDeactivate.
- OnActionSkillTick → `ServerEndActionSkill` unless blocked (first 3 s, or while Scramble waits).
- BL2 has the same ActionSkill.OnActionSkillWantsToDeactivate and IsDeactivateBlocked. The native that calls them on a key hold is UNREAD.

**BL2:**
- RetractDrones and its BPD are real.
- The session-9 repair_tails fixed its three bad tail refs: ActionSkillTime, StartTime_Drones and Cooldown_Drone now point to `_TPSw` / real copies, with Cooldown_Drone BaseValue 42.
- The activation `[41]` is still stubbed ("Retract"). It was stubbed after the launch-11 eip-0 crash (FACTS 55), which happened **before** that tail repair.

**drones.py:** refund = 0.4 × unused seconds over 3 s, on recall only; hold 0.6 s (invented); `_end_skill`.

**Verdict:**
- **KEEP-NATIVE candidate:** unstub `[41]`. Its bad tail refs, the probable crash cause, are now repaired, but this needs one launch to confirm.
- Otherwise **RECREATE** with the exact TPS rule above: refund on every end, (1 − T) × 42 × 0.45 × 0.4 per second for 3 s.
- Recall blocked for the first 3 s. The hold length is UNREAD.

## 5. Summary table

| skill | verdict | reason |
|---|---|---|
| Wolf as pet (enabler) | RECREATE | BL2 targets `MyActionSkill.GetInstanceData('Pet')` = DeathTrap, which stays None; call SetInstanceData('DeathTrap', Wolf) and clear it at Wolf health ≤ 2 |
| Skill_AirPower duration | RECREATE (end rule) | TPS = 35 + 2g via E2; build's InitialDuration 20 and the mod's 20 s are invented |
| Auxiliary Tanks | KEEP-NATIVE | +2g already in E2; cooldown +3 %·g native; `_extend` double-counts |
| SupportDroneHealthRegen | KEEP-NATIVE | cooked activation runs (logged); friend heal invented |
| RetractDrones | KEEP-NATIVE (unstub) / RECREATE | refund = (1−T)×42×0.45×0.4/s for 3 s on every end; mod's 0.4×left is wrong |
| Energize | RECREATE | Saint IO stubbed; 6 s then every 4 s, r 3000, shield not full → TPS Energize_TargetRegen |
| Fortify | KEEP-NATIVE | Fortify_Active is native; mod bonus doubles it |
| Overcharge | RECREATE | ActorList stub/None special move; +2.5 s, all players ≤ 3000 uu |
| Zero Hour | RECREATE | zone stubbed; TPS 8 % max HP/s (mod 1.5 %·g wrong), r 450, 0.5 s ticks, 12 s |
| Kill Switch | RECREATE trigger | kamikaze is cooked; set Desummon at health ≤ 2/end; delete the mod's instant blast |
| Omega Strike | KEEP-NATIVE | cooked in Wolf's attack (4 missiles, 4.8 s CD); mod's 8 s blast doubles it |
| Rolling Thunder | KEEP-NATIVE (needs pet) | cooked stacks every 5 s, no cap; mod cap 10 invented |
| Laser Guided | RECREATE | TPS-native SetAutoAimTarget; target is the enemy (mod passes Wilhelm's PC); +5 s on kill; delete bonus hits |
| Scramble | RECREATE | TPS-native AddActionSkillTime: Duration×min(0.25+0.05g, elapsed) |
| Fire Support | KEEP-NATIVE (needs pet) | the bolt reads the bonus; mod extra hit doubles it |
| Afterburner | KEEP-NATIVE (needs pet) | AirSpeed MT_Scale on pets |
| Suppression | KEEP-NATIVE (needs pet) | native kill skill 7 s solo; mod 5 s + damage bonus invented |
| Emergency Response | KEEP-NATIVE (needs pet) | native OnShieldDepletedAfterBeingFull; mod trigger differs |
| Venom Bolts | KEEP-NATIVE (needs pet) | cooked corrosive branch; ×4.7 extra hit invented |

## 6. UNREAD (not filled in)
1. **Recall input.** The native that calls `OnActionSkillWantsToDeactivate` on a key hold, and how long the hold is, in both games.
2. **Overcharge chain behaviour.**
   - Whether a Behavior_DebugMessage stub fires its out255 link in BL2.
   - Whether Behavior_SpecialMove with SpecialMove=None fires out0.
   - Whether SpecialMove out0 means move start or move end. This sets Wilhelm's own Overcharge timing (0–1.47 s).
3. **Pet target refresh.** How `bAutoUpdateContexts` / `SkillEffectUpdateIterval` 0.5 refresh TARGET_Pets targets when the pet appears after skill activation.
4. **Kill Switch death clamp.** Whether `ResourcePool.MinValue` (HealthMinValue = 1) stops death in BL2's or TPS's damage code.
5. **Laser Guided targeting.**
   - The native meaning of `Controller.ReceivedAmplifyDamageModifier` (which damage it scales), in both games.
   - Which actor TARGET_Self resolves to when `SkillEffectManager.ActivateSkill` is called with SkillInstigator = Wilhelm's PC and AdditionalSkillTarget = the enemy (drones' Laser Guided call).
   - How BL2's Behavior_ActivateSkill maps its Context to the skill instigator.
6. **Wolf's Fortify health bonus.** Which controller the grade attributes resolve on for Wolf (`Att_TotalHealthBonusFromSkills`, ControllerAttributeContextResolver).
7. **Zero Hour zone placement.** Behavior_Trace's direction with TraceEnd None. The skill text says the zone goes "underneath you".
8. **BinaryMath encoding.** The third dword (0x1e8482, 0x1e8487, 0x2dc6c2/3) is inferred from structure to be the operation (Add for the bolt multipliers). It is not decoded.
9. **ModifyTimer TimerId.** Our prop decoder drops the FName number (prints "BTIMER"). The wired events are Timer2 (Wolf Rolling Thunder) and Timer3 (Saint IO).
10. **Metronome timing.** Whether Behavior_Metronome re-reads TickInterval (FireDelay) every tick or only at start.
11. **PaintTarget.** Where Wolf's graph named variable `PaintTarget` gets its value; it is not written in the graph.
12. **Energize_TargetRegen ordering.** Whether E0's Init is evaluated before or after its BPD's +0.01 s `_Target` copy.
13. **IsLowEnoughToDie operator.** Partial decode: native#178 read as LessEqual_FloatFloat, with 2.0.
14. **Omega explosion damage.** How the Omega parent/child Explode damage is evaluated (BinaryMath inputs; parent radius 64 vs projectile DamageRadius 600).
15. **BL2 Deathtrap side effects.** TryToShareShields and TryToActivateMedicBeam gating once DeathTrap = Wolf.
16. **No runtime measurement.** No drone skill point has ever been taken in a logged launch (`grades {}`).
