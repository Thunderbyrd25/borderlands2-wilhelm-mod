# Cold War: when does "status applied to enemy" fire? BL2 vs TPS (offline RE, 2026-11-17)

Question: when an enemy that already has a status is hit by that status again, does the engine raise the skill
event `OnAppliedStatusEffectToEnemy` again? Is the status refreshed, stacked or ignored? BL2 and TPS separately.

Method: no game launches, no mod files touched. Script bytecode was decompiled from the BL2 and TPS WillowGame.upk
(the cryo mod's `uscript.py`, plus a copy pointed at `borderlands2-wilhelm-mod/work/tps`). Natives were disassembled
with capstone from both exes. Status definitions were read with `upk_dump_props.Pkg` from each game's Startup.upk.

## Short answer

**The two games behave the same.** Both raise the event only for a **new affliction**: the target must have *no*
active status of that **StatusEffectType** at the moment of the call, from any instigator. Once an enemy has
corrosion on it (from anyone), more corrosive hits do not raise the event again until every corrosive instance on
that enemy has expired.

What a repeat hit does is also the same in both games, and it depends on the definition, not on the game:

| Status | Region-specific | Re-application in both games |
|---|---|---|
| `GD_Shock.Status_Shock` (2 s) | False | One instance per enemy. A stronger hit (higher DPS) replaces the whole instance; otherwise the existing one gets `TotalElapsedTime = 0`. |
| `GD_Incendiary.Status_Incendiary` (5 s) | True (class default) | Per hit region. A hit on a clean region adds a **second instance**. A hit on a burning region spreads a new instance to the first clean adjacent region, or refreshes/replaces the existing one if every adjacent region is already burning. |
| `GD_Corrosive.Status_Corrosive` (8 s) | True (class default) | Same as incendiary. |

So corrosion is "stacked across regions and refreshed", and none of those repeat hits raise the event. With an 8 s
duration that gets refreshed and spread under sustained fire, the enemy almost never goes clean between bursts. That
explains the low Cold War proc rate for corrosion. TPS has the same rule, so TPS's own Cold War should show the same
bias. This is inferred from the shared code; I did not measure it in TPS.

## Where the event is raised: script, not native (both games)

`WillowGame.StatusEffectsComponent.ApplyStatusEffect` is an **UnrealScript** function in both games (`native=0`,
flags `0x824802`). `ESkillEventType` index 36 is `SEVT_AppliedStatusEffectToEnemy` in both enums (BL2 has 44 values,
TPS has 92, and indices 33-42 match).

BL2 (`ApplyStatusEffect`, bytecode offsets):

```
@  40  L3 = WillowPlayerController(InstigatedBy)
@  64  L5 = IsAffectedWithStatusEffectType(StatusEffectDefinition.StatusEffectType)
@ 110  if (L3 != None && !L5)
@ 133    L7 = Pawn(Owner) ; L9 = L3.GetSkillManager()
@ 212    L9.NotifySkillEvent(36 /*SEVT_AppliedStatusEffectToEnemy*/, L3, L7.Controller, _, _, StatusEffectDefinition)
@ 283  if (bIsRegionSpecific) L11 = IsRegionAffectedWithStatusEffect(HitRegion, def) else { HitRegion = None; L11 = L5 }
@ 377  duration = BaseDuration * TargetStatusEffectDurationModifier ; if (duration <= 0.0001 && !infinite) skip to @3703
...    build ASE (Duration, TotalElapsedTime = 0, EventInstigator, DPS, ...)
@3276  if (L11) UpdateRegionData(ASE)  [if it moved to another region: L11 = false]
@3393  else ActiveStatusEffects.AddItem(ASE)
@3620  if (!L11) RunBehaviors(OnDurationBegin) ; RunBehaviors(OnApplication)
@3858  if (!L5) { den stat, AppliedEffectStatId, reset OngoingEffects[type], NotifySkillEvent(40 /*OnStatusEffectTypeBegin*/) on the victim }
```

TPS (`ApplyStatusEffect`) is the same code with one added parameter, `bAllowOneInstancePerInstigator` (last, default
false):

```
@  65  if (bAllowOneInstancePerInstigator && InstigatedBy == None) return
@  97  L5 = IsAffectedWithStatusEffectType(type)
@ 143  L7 = bAllowOneInstancePerInstigator ? IsAffectedWithStatusEffectTypeDueToInstigator(type, InstigatedBy) : L5
@ 218  if (L3 != None && !L7) ... @320 NotifySkillEvent(36, L3, L9.Controller, _, _, StatusEffectDefinition)
@ 391  L13 = region-specific ? (flag ? IsRegionAffected...DueToInstigator : IsRegionAffectedWithStatusEffect) : L7
...    (TPS extras: frozen dialog for type 7 Ice, more element DPS modifiers, achievement 48, ActivateEffectSkill(ASE) on a new instance)
@3787  if (L13) UpdateRegionData(ASE) else { ActivateEffectSkill(ASE); ActiveStatusEffects.AddItem(ASE) }
@4388  if (!L7) { ... NotifySkillEvent(40, ...) }
```

The flag is the only way TPS can differ. A full scan of every WillowGame script function in both games finds:

- `NotifySkillEvent(36, ...)` is called **only** from `ApplyStatusEffect`, in both games.
- Script callers of `ApplyStatusEffect`:
  - BL2: `WillowPawn.Behavior_Killed` and `WillowAIPawn.ApplyExtraRagdollDeathImpulsesAndStatusEffect`.
  - TPS: the same two, plus `Behavior_AttemptStatusEffect.AttempEffect`, which passes `bAllowOneInstancePerInstigator`
    (a BPD behaviour property).
- The weapon/projectile hit path is native and **passes false** (below). Gun hits therefore use the type-wide rule in
  TPS too.

The two event-gate details also match in both games:

- The event is sent before the duration > 0 check, so it fires even when the application then does nothing.
- It fires only when `InstigatedBy` is a WillowPlayerController.

## Natives (addresses are VAs, image base 0x400000)

| What | BL2 | TPS |
|---|---|---|
| FName "ApplyStatusEffect" init (string / global) | 0x18C46F4 / 0x1AD0F74 | 0x17A25EC / 0x19A5D14 |
| `eventApplyStatusEffect` thunk (FindFunction + ProcessEvent) | 0x1043E50 | 0xF516E0 |
| per-hit roll then apply (caller 1) | 0x1045C90 | 0xF52000 |
| `execRollChanceForStatusEffect` (calls caller 1) | 0x128A8D0 (call @0x128AB26) | 0x1173E30 (call @0x1174095) |
| spread-to-other-target roll (caller 2, `bIsFromSpreading=1`) | 0x1045D70 | 0xF520F0 |
| tick spread loop (caller 3, `bIsFromSpreading=1`) | 0x10491A0 (call @0x104A55E) | 0xF53680 (call @0xF54AB3) |
| `execIsAffectedWithStatusEffectType` / impl | 0x124AD30 / 0x10274E0 | 0x11304C0 / 0xF446C0 |
| `execIsRegionAffectedWithStatusEffect` / impl | 0x124ADD0 / 0x101DE30 | 0x11306C0 / 0xF42580 |
| SkillDefinition event dispatcher (static FName "OnAppliedStatusEffectToEnemy") | 0xFC6210 (string 0x17F19D0) | 0xEC54C0 (string 0x16BA730) |

Caller 1 is the per-hit path:

1. Rolls the chance (`0x1027680` / `0xF44AE0`) against `appRand` (with a force-flag global, `0x1ACCE70` /
   `0x19A0CF4`).
2. Calls the ApplyStatusEffect thunk with `bIsFromSpreading=0`. TPS also pushes `0` for
   `bAllowOneInstancePerInstigator` (`push 0` @0xF520B0).
3. Has no "already affected" check of its own: **every hit that wins the chance roll calls ApplyStatusEffect**. The
   new-vs-existing decision is made only in script.

TPS caller 1 has one extra early-out, `test byte [arg+0x60],0x40` (@0xF5203A), on an argument I did not identify. It
can only cancel a whole application, so it cannot make the event fire more often.

`IsAffectedWithStatusEffectType` has the same body in both games (array stride 0x84 in BL2, 0x8C in TPS). It loops
over `ActiveStatusEffects` (`this+0x68/+0x6C`) and returns 1 if any `ASE.StatusEffectDefinition` (`+0x20`) has a
`StatusEffectType` byte equal to the argument (`def+0xEC` in BL2, `def+0xF8` in TPS). It **does not filter by
instigator** and does not compare definitions.

`IsRegionAffectedWithStatusEffect` matches an entry when **type** (`def+0xEC/+0xF8`) **and** `ASE.HitRegion`
(`+0x24`) are equal, and returns its index. It matches by type, not by definition, in both games.

## Re-application: `UpdateRegionData` (identical bytecode in both games)

```
if (def.bDoesDamageOverTime && IsRegionAffectedWithStatusEffect(ASE.HitRegion, def, out idx)) {
    if (ASE.HitRegion != None)
        foreach ASE.HitRegion.AdjacentHitRegions(R)
            if (!IsRegionAffectedWithStatusEffect(R, def)) { ASE.HitRegion = R; ActiveStatusEffects.AddItem(ASE); spread = true; break }
    if (!spread) {
        if (ASE.DamagePerSecond > Active[idx].DamagePerSecond) Active[idx] = ASE (keeps AccumulatedSpreadTime)   // full replace: new duration, new instigator
        else Active[idx].TotalElapsedTime = 0                                                                     // refresh duration only
    }
}
```

A non-DoT status that is already present gets neither a refresh nor a new instance (none of the three here are
non-DoT).

## Definitions (read from both Startup.upk files, identical)

- Class default `Default__StatusEffectDefinition.bIsRegionSpecific = True` in both WillowGame.upk.
- `Status_Corrosive`: BaseDuration 8, DoT, region-specific (default).
- `Status_Incendiary`: BaseDuration 5, DoT, region-specific (default).
- `Status_Shock`: BaseDuration 2, DoT, `bIsRegionSpecific = False`.

## Verdict on the Wilhelm note (elements.py, Cold War section)

"BL2's ApplyStatusEffect sends its status-applied skill event only when the target was not already affected" is
**correct**, and TPS has the same rule. Three precise points:

- "Already affected" means by that status **type**, from anyone (a teammate's or an enemy's corrosion counts), not
  "by him".
- Repeat hits in both games refresh or replace the existing instance, and on corrosion and fire they also add
  instances on other hit regions. None of those raise the event.
- The mod's scan path forgets an (enemy, element) pair only when no instance of his remains. That matches the engine
  closely, but the engine's reset needs **every** instance of the type, from anyone, to be gone.

The lower corrosion proc rate is therefore engine-faithful (same in TPS), not a BL2-vs-TPS difference.

## Confidence

- High that the event condition is "no active status of that type on the target", in both games: the code was read
  directly in both games, and there is a single raise site in each.
- High that re-application refreshes or replaces, and that region-specific statuses stack across regions, in both
  games.
- High that weapon hits pass `bAllowOneInstancePerInstigator = false` in TPS.
- Not checked: whether any TPS BPD behaviour (`Behavior_AttemptStatusEffect` with the flag set) applies incendiary,
  shock or corrosive with the per-instigator rule. This only matters for statuses applied by a behaviour, not by gun
  hits.
