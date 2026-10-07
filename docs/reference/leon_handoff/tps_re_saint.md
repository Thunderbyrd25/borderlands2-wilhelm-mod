# TPS Saint (WillowGame.OzSupportDrone) - reverse-engineered rules

**TL;DR.** Saint's movement is in one native function: an override of `Actor::physCustom` at `0x00ea5060`. `InitializeMovement` puts him in `PHYS_Custom` (14). Every tick he:

1. Builds a **wish point**: the followed pawn's location plus a socket offset rotated by the pawn's **yaw only**.
2. **Clamps** his distance from the pawn to a shell between 105 and 795 uu.
3. Either **lerps** onto the wish point (when within 35 uu of it) or **flies over a sphere** around the pawn. In flight the radius eases toward the socket's length at 250 uu/s. The velocity gets a damping term, an acceleration toward a point one max-speed step along the great circle, and the 800 cap. The new position is then re-projected onto the sphere.
4. Writes `Location` directly. There is no sweep and no collision.
5. **Turns to face the pawn**. Rotation is an RLerp with alpha `2.0*dt`, and pitch is clamped to ±910 rotator units (±5°).

The socket is re-chosen **at random every 2.5 s**. It is also re-chosen when zoom starts (the zoom array then holds the "Emergency" socket names) and when the wish point is inside geometry. A candidate socket is rejected if the point is inside geometry (extent 30) or if the line from the pawn to it is blocked.

**Not in the code:** no health or "emergency" logic, no death or FFYL handling, no particles, beams, sounds or animation. The heal beam and the regen are data in `Skill_SupportDroneHealthRegen`.

Method: static reading of `BorderlandsPreSequel.exe` (capstone, plus a Ghidra 12.1.3 headless decompile in the scratch dir) and of cooked TPS packages. The game was never run, and nothing here is measured live. "DERIVED" marks arithmetic done on read formulas, not observations.

---

## 0. Field map (how the offsets were named)

The offsets come from a UE3 property-layout calculator (scratch `re_saint/layout.py`). It walks each class's `UField.Next` chain in the TPS script packages, packs bools into bitfields, and aligns Matrix, Plane and Quat to 16 bytes. Every computed size matches the size the exe passes to the class registrar (`push <size>` before `call 0x00e13860`):

| class | computed | registered (site) |
|---|---|---|
| Actor | 0x188 | 0x188 (`0x0067214b`) |
| WillowInteractiveObject | 0x3cc | 0x3cc (`0x00fc548b`) |
| **OzSupportDrone** | 0x404 | 0x404 (`0x00ebc534`) |
| InteractiveObjectDefinition | 0x17c | 0x17c (`0x00fc190b`) |
| **OzSupportDroneDefinition** | 0x1e8 | 0x1e8 (`0x00eb6b14`) |
| PrimitiveComponent / SocketComponent | 0x210 / 0x220 | 0x210 / 0x220 |
| Pawn / Controller / PlayerController / WillowWeapon | 0x748 / 0x75c / 0x9d8 / 0xfb0 | same |

The offsets used by the native code:

| offset | field | evidence in code |
|---|---|---|
| Actor+0x60 / 0x6c | Location / Rotation | read and written everywhere |
| Actor+0x9c / 0x9e | Physics / Role | `cmp byte [esi+0x9e],3` (ROLE_Authority); setPhysics writes `[esi+0x9c]` (`0x008a6e32`) |
| Actor+0xa4 | Owner | copied into ActorToFollow |
| Actor+0xb8 mask 0x80000 | bNetDirty | `or [esi+0xb8],0x80000` |
| Actor+0x104 | Velocity | |
| Drone+0x3cc | CurrentSelectedOffsetRadius (float) | |
| Drone+0x3d0 | CurrentLocationToFollowOffset (Vector) | |
| Drone+0x3dc | CurrentRotationToFollowOffset (Rotator) | written only, never read natively |
| Drone+0x3e8 | ChangeFollowOffsetTimer | |
| Drone+0x3ec | DroneDefinition | |
| Drone+0x3f0 | ActorToFollow | |
| Drone+0x3f4 | LastActorToFollowLocation | |
| Drone+0x400 | bits: 1 bReachedWishLocation, 2 bPreventMovement, 4 bWasPlayerWeaponZoomed | |
| Def+0x17c / 0x188 / 0x194 | ToFollow / Emergency / Zoom socket arrays (TArray<FName>: data, num) | |
| Def+0x1a0 | SpawnToFollowSocketComponentOffset (FName) | |
| Def+0x1a8 | ChangeFollowOffsetDelay | |
| Def+0x1ac | bits: 1 bSetLocationToWishOnSpawn, 2 bUsePawnRotation, 4 bShowDebugInfo | |
| Def+0x1b0..0x1d8 | OffsetMin, OffsetMax, ReachWishThreshold, RadiusSpeed, MaxSpeed, Accel, Decel, ReachedDistanceLerpAlpha, RotationLerpAlpha, MinPitch, MaxPitch | |
| Def+0x1dc | CollisionExtent | |
| SocketComponent+0x1dc / +0x210 | PrimitiveComponent.Translation / SocketName | |
| Pawn+0x1ac / +0x480 | Controller / Weapon | |
| WillowWeapon+0xa42 | ZoomState (EZoomState: ZST_NotZoomed, ZoomingIn, Zoomed, ZoomingOut) | `0x010f32f0`: `cmp byte [ecx+0xa42],0; setne` |

The socket arrays are plain `TArray<FName>`, not structs. In the schema, the arrays' `Inner` property is a NameProperty. The raw cooked bytes are (count, then FName index and number pairs), for example ToFollow `05000000 1f120000 02000000 ...`. FName number N+1 means suffix `_N`.

**Saint's effective data.** IO_SupportDrone fills in what it sets. Anything it does not set falls back to `WillowGame.Default__OzSupportDroneDefinition`.

- From IO_SupportDrone: OffsetMin 100, OffsetMax 800, ReachWishThreshold 35, RadiusSpeed 250, MaxSpeed 800, Accel 35, Decel 15, RotationLerpAlpha 2.0, MinPitch -5, MaxPitch 5, bSetLocationToWishOnSpawn **False**, CollisionExtent raw `0000f041 x3` = (30,30,30).
- **From class defaults:** ChangeFollowOffsetDelay **2.5**, **bUsePawnRotation True**, ReachedDistanceLerpAlpha **2.0**, SpawnToFollowSocketComponentOffset **None**, bShowDebugInfo False.

Socket translations, re-read from TPS `GD_Enforcer_Streaming.Pawn_Enforcer.SocketComponent_226..233`. Pawn space: X forward, Y right, Z up.

| socket | Translation | length = target radius |
|---|---|---|
| SupportDrone_Socket_1 | (13.83, -150.24, 92.0) | 176.71 |
| _Socket_2 | (47.64, 195.77, 92.0) | 221.49 |
| _Socket_3 | (144.46, -60.76, 140.25) | 210.31 |
| _Socket_4 | (140.32, 109.44, 128.5) | 219.50 |
| _Socket_5 | (199.07, 0.0, 172.75) | 263.58 |
| SupportDrone_EmergencySocket_1 | (-118.58, -83.47, 92.0) | 171.73 |
| _EmergencySocket_2 | (-121.54, 151.71, 92.0) | 215.06 |
| _EmergencySocket_3 | (-23.35, -0.32, 186.75) | 188.20 |

---

## 1. Where the native code is (complete inventory)

- **R1.1** OzSupportDrone has exactly three native vtable overrides. Its vtable is `0x016b88c8`; the parent WillowInteractiveObject's is `0x016b62e0`. Both have 267 entries. A slot-by-slot diff, including all interface tables, finds only these:
  - slot 1 `0x00f407e0`: a class check (`Class->SuperStruct != WIO::StaticClass`).
  - slot 2 `0x00eba3d0`: the deleting destructor (`0x00eba250` only restores vtables).
  - **slot 160 (+0x280) `0x00ea5060`**: physCustom. In Actor and WIO this slot is `0x0103bcc0` = `ret 8`.

  The constructor is `0x00eb9f50`.
- **R1.2** Slot +0x280 is physCustom. `performPhysics` (`0x0089deb0`) switches on `Physics` (byte +0x9c), and its `case 14` calls `vtbl+0x280` (Ghidra out4.c). `EPhysics[14] = PHYS_Custom`, read from TPS `Engine.upk`.
- **R1.3** The only other native code for Saint is `AOzSupportDrone::execInitializeMovement` (`0x0116b740`), whose implementation is `0x00ea4880`. All the code these functions reach:
  - `0x00e94ff0` GetWish
  - `0x00e9cd50` ChooseOffset
  - `0x00e957a0` TrySetOffsetFromSocket
  - `0x00e96200` FindSocket

  Direct-call xrefs: GetWish, ChooseOffset, FindSocket and TrySet are called only from inside this set. physCustom has no direct callers (vtable only).
- **R1.4** No other native code refers to the classes. The AOzSupportDrone class pointer `0x019a015c` is referenced only at its registration. The definition class pointer `0x019a0160` is referenced only by the registration and by InitializeMovement's cast.
- **R1.5** The complete list of things these functions call:
  - setPhysics (`vtbl+0x258` = `0x008a6e10`)
  - `rand` (MSVCR100 import `[0x0150d57c]`)
  - `atan2` / `acosf` (CRT SSE2)
  - Pawn `vtbl+0x1b8`; Controller `vtbl+0x3f8`
  - `0x007e1f00` EncroachingWorldGeometry
  - `0x007e2170` SingleLineCheck
  - two cast helpers: `0x00e20a30` = Cast\<WillowPlayerPawn\>, `0x00e20d90` = Cast\<WillowWeapon\>
  - `0x010f32f0` (ZoomState != 0)

  **There is no particle, beam, sound, animation, damage or HUD call.**
- **R1.6** Script side: `OzSupportDrone.InitializeFromDefinition` calls `WillowInteractiveObject.InitializeFromDefinition` and then `InitializeMovement`. `GetTargetName` is covered in R9.5. A byte scan of all WillowGame bytecode found no other script references to the drone's fields; the 4-byte matches outside those functions were checked and are false positives.

## 2. Spawn and initialisation (`InitializeMovement`, 0x00ea4880)

- **R2.1** `setPhysics(PHYS_Custom=0xe, NULL, (0,0,1))` runs unconditionally (`push 0; push 0xe; call [edx+0x258]`).
- **R2.2** `DroneDefinition = Cast<OzSupportDroneDefinition>([this+0x1f0])`. The class-chain walk compares against `0x019a0160`. If the cast fails, nothing else happens.
- **R2.3** On the server (`Role == 3`) only:
  - **`ActorToFollow = Owner`** (`mov eax,[esi+0xa4]; mov [esi+0x3f0],eax`) and bNetDirty is set.
  - Then `ChooseOffset(bSpawn=1, bZoom=0)`. Saint's SpawnToFollow name is None, so this is a normal random pick (R4).
- **R2.4** bSetLocationToWishOnSpawn is False for Saint, so:
  - `CurrentLocationToFollowOffset = RotZ(-src.Yaw) · (Location - ActorToFollow.Location)`. The quaternion comes from an FRotationMatrix built from yaw only (`neg eax` on Rotation.Yaw), and src = ActorToFollow because bUsePawnRotation is True.
  - `CurrentRotationToFollowOffset = [0x01973690]`. This is a BSS global; see UNREAD.
  - `bPreventMovement |= 1` (`or [esi+0x400],2`).

  **Effect:** the socket offset ChooseOffset just set is overwritten by Saint's actual spawn offset. bPreventMovement then freezes him in world space (R5.3). He stays put until one of these happens:
  - the 2.5 s timer re-chooses a socket;
  - his distance from the pawn leaves [100, 800];
  - zoom starts;
  - the wish point is inside geometry.

  CurrentSelectedOffsetRadius keeps the radius of the socket chosen in R2.3.
- **R2.5** If bSetLocationToWishOnSpawn were True, Location and Rotation would be set to GetWish's output. Saint does not use this.
- **R2.6** Velocity is set to the global `[0x01963320]` on every role (BSS, see UNREAD). On the server, `LastActorToFollowLocation = ActorToFollow.Location`.
- **R2.7** Who the Owner is: the `Projectile_SaintSpawner` graph passes `MyOwner <- named variable "Player"`, which comes from `OnSpawn.Instigator` (BPD_1 variable links) into `Behavior_SpawnFromPopulationSystem_25`. That behaviour forwards MyOwner to `PopulationMaster.SpawnActor` (script `Behavior_SpawnFromPopulationSystem.ApplyBehaviorToContext`). **So ActorToFollow is the Wilhelm player who threw the spawner.** No code changes it afterwards: R1.3 and R1.6 list every writer. Other players are never followed.

## 3. The wish point (`GetWish`, 0x00e94ff0)

- **R3.1** If ActorToFollow or DroneDefinition is NULL, return 0. Otherwise A = ActorToFollow.Location.
- **R3.2** The rotation source is ActorToFollow when `def.bUsePawnRotation` is set. **Saint uses this (class default True).**
  - Otherwise it is `AF->vtbl[0x1b8]()->Controller`, when that is non-NULL.
  - Pawn's `vtbl+0x1b8` is `0x0089c090`: it returns the pawn itself if `Pawn.Controller(+0x1ac)` is non-NULL and `Controller->vtbl+0x324()` is non-NULL.
  - `vtbl+0x324` is NULL for Actor and Controller and returns `this` for PlayerController (`0x00a83500`). So it means "the pawn, if a PlayerController owns it".
- **R3.3** Only **Yaw** is used. The code builds FRotationMatrix(0, Yaw, 0), turns it into an FQuat, and rotates with q·v·q⁻¹ (the `*2` cross-product form).
- **R3.4** Jump rule: if `AF.Physics == PHYS_Falling (2)` **and** `AF.Velocity.Z > 0`, then `baseZ = A.Z - CurrentLocationToFollowOffset.Z`; otherwise `baseZ = A.Z` (`cmp byte [esi+0x9c],2`, `comiss [esi+0x10c],0`, `subss [edi+0x3d8]`).
  - `W = (A.X + o.X, A.Y + o.Y, baseZ + o.Z)`, where `o = RotZ(Yaw)·CurrentLocationToFollowOffset`.
  - A yaw rotation keeps Z, so **while the pawn is rising in a jump the wish height equals the pawn's own Z**. The socket's height offset drops out.
- **R3.5** WishRot = `(A.X - W.X, A.Y - W.Y, baseZ - W.Z).Rotation()` with Roll 0. It faces the pawn and is only used when bSetLocationToWishOnSpawn is set. Returns 1.

## 4. Picking a socket (`ChooseOffset(bSpawn, bZoom)` 0x00e9cd50, `TrySet(sock, bZoom)` 0x00e957a0, `FindSocket` 0x00e96200)

- **R4.1** `FindSocket(name)` walks `ActorToFollow.AllComponents` (+0x54/+0x58) and returns the first entry that IsA `USocketComponent` (class `0x019891d8`, registered size 0x220) and whose `SocketName` (FName index **and** number at +0x210/+0x214) equals the name.
- **R4.2** ChooseOffset order:
  1. If `bSpawn` and SpawnToFollow is not None, try that one socket. Saint skips this.
  2. **If `bZoom`:** use `ZoomSocketToFollowSocketComponentOffset`. Start at `i = rand() % Num`, make Num attempts with `TrySet(s, 1)`, and step `i = (i+1) % Num` after each rejection. If all fail, return. There is no fallback.
  3. **Else:** use `ToFollowSocketComponentOffset` with the same random-start ring and `TrySet(s, 0)`. **Fallback:** loop `k = 0 .. EmergencyToFollow.Num-1`, but each step reads **`ToFollow[k]`** in order. Asm: `cmp [eax+0x18c]` is the Emergency count, then `mov eax,[ebx+0x17c]` is the ToFollow data. Ghidra out1.c lines 998-1016 agree.

  **The Emergency array's names are never read.** No `+0x188]` access exists in any of the functions. For Saint the fallback is: try Socket_1, Socket_2, Socket_3 in order.
  - Quirk: if the name is None or FindSocket fails, `i` does not advance.
- **R4.3** On success (`0x00e9cff0`):
  - `CurrentSelectedOffsetRadius = |CurrentLocationToFollowOffset|`; if Max < it, set it to Max; then if it < Min, set it to Min.
  - Clear bReachedWishLocation and bPreventMovement (`and 0xfffffffc`).
  - Set bNetDirty.
  - `ChangeFollowOffsetTimer = 0`.

  On total failure, none of that happens, so the timer keeps running and the pick is retried the next tick.
- **R4.4** TrySet(sock, bZoom) does the following, in order:
  1. **`CurrentLocationToFollowOffset = sock.Translation`** (PrimitiveComponent.Translation; the component's Rotation and Scale are ignored). `CurrentRotationToFollowOffset = Translation.Rotation()`, Roll 0. **These are written before any check, so a rejected socket still leaves its offset behind.** If every candidate fails, the offset is the last tried socket while the radius and timer stay unchanged.
  2. `pc = Pawn.Controller` (as in R3.2), else NULL. Candidate `C = A + RotZ(src.Yaw)·T`, with src as in R3.2.
  3. **Zoom test** (only when `bZoom && pc`): `pc->vtbl+0x3f8(&VL, &VR, 0)` gets the player view point (WillowPlayerController `0x0105f0e0`). Then:
     - F = VR.Vector(); Rv = FRotator(VR.Pitch, VR.Yaw + (int)(90*182.04445), 0).Vector().
     - **Reject if dot(C - A, F) > 0**, i.e. the candidate is in front of the view.
     - Let s1 = dot(C - A, Rv) and s2 = dot(Saint.Location - A, Rv). **Reject if (s1 < 0 and s2 > 0) or (s1 > 0 and s2 < 0)**, i.e. the candidate is on the other side from Saint's current side.
     - The test uses the pawn location A as origin, not the camera location.
  4. **Geometry test:** reject if `EncroachingWorldGeometry(C, def.CollisionExtent=(30,30,30), bUseComplexCollision=1, NULL)` returns true. Function `0x007e1f00`: MultiPointCheck with flags `0x22c6 | 0x20000` = Movers|Level|Blocking|LevelGeometry|StopAtAnyHit|Terrain|ComplexCollision; returns 1 on any hit.
  5. **Line-of-sight test:** `SingleLineCheck(Hit, Source=Saint, End=C, Start=A, TraceFlags=0x20df (TRACE_AllBlocking), Extent=0)` (`0x007e2170`). Reject if `Hit.Actor` is non-NULL and is not ActorToFollow. Otherwise accept.
- **R4.5** When re-picks happen:
  1. **Timer:** on the server, every tick does `Timer += dt`. When **`Timer > 2.5`**, it calls `ChooseOffset(0, bWasPlayerWeaponZoomed)` (the previous tick's zoom flag). The same socket can be picked again. The timer resets only on success.
  2. **Zoom start:** each server tick computes `zoom = Cast<WillowPlayerPawn>(AF) && Cast<WillowWeapon>(Pawn.Weapon) && Weapon.ZoomState != ZST_NotZoomed`, so ZoomingIn, Zoomed and ZoomingOut all count. It stores zoom in bWasPlayerWeaponZoomed. **On the rising edge it calls `ChooseOffset(0, 1)` (zoom array)** and recomputes the wish. Zoom ending does not trigger an immediate re-pick; the next timer pick uses the normal array.
  3. **Wish inside geometry:** on every other server tick, if `EncroachingWorldGeometry(W, (30,30,30), complex)` is true, it calls `ChooseOffset(0, zoom)` and recomputes the wish (`0x00ea5167..0x00ea51c8`).

  **There is no health or low-HP "emergency" mode anywhere in the native code.**

## 5. Movement every tick (`physCustom(dt)`, 0x00ea5060; Ghidra out1.c)

```
A = AF.Location ; P0 = Location ; d = P0 - A
if |LastActorToFollowLocation - A|^2 <= 10 && bReachedWishLocation:
    Velocity -= Velocity * (Decel*dt) ; return            // idle: no move, NO rotation update
LastActorToFollowLocation = A ; bReachedWishLocation = 0
P = P0
if |d|^2 > Max^2:  P = A + normalize(d)*(Max-5) ; bPreventMovement = 0        // snap to 795 uu
elif |d|^2 < Min^2: P = (|d|^2 > 0.1) ? A + normalize(d)*(Min+5) : W ; bPreventMovement = 0   // 105 uu
if bPreventMovement: return                                          // no move, no rotation
if |P-W|^2 <= Thr^2 && |P0-W|^2 <= Thr^2:          # "reached" branch (Thr 35)
    a = clamp(ReachedDistanceLerpAlpha*dt, 0, 1)     # 2.0*dt
    N = P + (W-P)*a
    bReachedWishLocation = |N-P0|^2 < 100            # moved < 10 uu this tick
    Velocity -= Velocity*(Decel*dt) ; Location = N
else:                                                # "travel" branch
    rel = P - A ; r = |rel| ; R = CurrentSelectedOffsetRadius ; s = RadiusSpeed*dt
    R' = (R > r) ? min(r+s, R) : max(r-s, R)         # radius eases to the socket length at 250 uu/s
    step = MaxSpeed*dt / R'                          # radians along the sphere
    u = normalize(rel) ; w = normalize(W - A) ; ang = acosf(dot(u,w))
    if |ang| >= 1e-8:                                # else: no translation at all this tick
        t = step / ang                               # NOT clamped (t>1 overshoots)
        (P1,Y1) = u.Rotation() ; (P2,Y2) = w.Rotation()      # appRound(atan2*65535*0.15915494)
        Yi = Y1 + (int)((float)(short)(Y2-Y1) * t)          # yaw delta wrapped to short
        Pi = P1 + (int)((float)(P2-P1) * t)                 # pitch delta NOT wrapped
        T  = A + R' * (cos Pi cos Yi, cos Pi sin Yi, sin Pi) # GSinTable 0x01963500
        Velocity -= Velocity*(Decel*dt)
        Velocity += Accel * normalize(T - P)         # Accel added per TICK, no dt
        if |Velocity| > MaxSpeed: Velocity = normalize(Velocity)*MaxSpeed
        Q = P + Velocity*dt
        Location = A + R' * normalize(Q - A)         # re-projected onto the sphere
                                                     # (|Q-A|^2==1 kept, <1e-8 -> A)
# rotation, after either branch
b = clamp(RotationLerpAlpha*dt, 0, 1)               # 2.0*dt
(TP,TY) = (A - Location).Rotation()                 # face the followed pawn
Pitch += (int)((short)(TP-Pitch)*b) ; Yaw += (int)((short)(TY-Yaw)*b) ; Roll += (int)((short)(-Roll)*b)
if Pitch < (int)(MinPitch*182.04445) (= -910): Pitch = -910
elif Pitch >= (int)(MaxPitch*182.04445) (= 910): Pitch = 910
Rotation = (Pitch,Yaw,Roll)                          # direct write
if |Yaw - TY| > 10: bReachedWishLocation = 0         # raw int difference, no wrap
```

What the code shows, step by step:

- **R5.1** Entry gate (`0x00ea506c..0x00ea5092`): the function does nothing if ActorToFollow or DroneDefinition is NULL. The timer, zoom and geometry steps run **only on the server** (`Role == 3`). The movement and rotation below run on every role.
- **R5.2** Idle early-out (`comiss xmm2,[0x0156363c]=10.0`; `test [esi+0x400],1`). The 10 is **squared** distance, so the pawn must have moved more than about 3.16 uu since the last full update to wake Saint.
- **R5.3** Distance clamp (`[edi+0x1b4]` squared; `subss [0x0154d868]=5.0`; `[edi+0x1b0]`; `0.1` at `[0x0155e7a0]`). **This is the only "teleport".** After a big jump or fast travel, Saint snaps to 795 uu from the pawn along his old direction in a single tick, then flies in. Below 100 uu he is pushed out to 105.
- **R5.4** The reached branch and the travel branch are exactly as in the block above. Constants: `[0x01551df0]=65535`, `[0x0154d130]` (double, used in the 1/2π role), `[0x015520b0]` (1e-8 floor), `__libm_sse2_acosf` and `__libm_sse2_atan2` (Ghidra lines 263-277).
- **R5.5** DERIVED (from the formula, not measured): the per-tick damping plus a per-tick, dt-free acceleration give a steady speed of `Accel / (Decel*dt)` = 35/(15·dt). That is 140 uu/s at 60 fps and 70 uu/s at 30 fps, i.e. about 2.33 uu of travel per frame whatever the fps. The 800 cap only binds above roughly 343 fps. So **Saint's flight speed depends on frame rate in TPS itself**.
- **R5.6** Rotation constants: `RotationLerpAlpha` is read at `[eax+0x1d0]`, and 182.04445 at `[0x015615a8]`. Saint always turns toward the pawn's location, yaw and pitch, with pitch limited to ±5°. In the idle early-out and the bPreventMovement return, the rotation is **not** updated.
- **R5.7** Collision: Saint's definition sets `CollisionType COLLIDE_NoCollision`, and physCustom writes Location and Rotation directly, with no MoveActor or SetLocation in any of the R1.3 functions. **His flight path is never swept and can pass through walls.** The only collision queries are the socket checks and the per-tick wish check in R4.4 and R4.5.
- **R5.8** No physicsRotation: performPhysics only calls it when RotationRate is non-zero (`0x0089deb0`, Ghidra out4.c line 124). Default__Actor, Default__WillowInteractiveObject and Default__OzSupportDrone do not set RotationRate, so it is (0,0,0).
- **R5.9** Networking:
  - Replicated (CPF_Net, from the script schema): ActorToFollow, CurrentLocationToFollowOffset, CurrentRotationToFollowOffset, CurrentSelectedOffsetRadius.
  - WIO defaults: RemoteRole SimulatedProxy, NetUpdateFrequency 4.0. bReplicateMovement True comes from Default__Actor.
  - Clients run the same movement on the replicated offset and radius but never pick sockets.

## 6. Player death, downed state and lifetime

- **R6.1** No native code reads the followed pawn's health, bIsInjured, bIsDead or Controller state, apart from the weapon zoom read. Saint keeps following the pawn while it is in FFYL. Whether ActorToFollow becomes NULL once the pawn is destroyed is an engine GC matter (UNREAD); physCustom just returns while it is NULL.
- **R6.2** Despawn is graph data, not native code. In ActionSkill_AirPower, `ServerDestroySupportDrone` runs (work/bpd_airpower.txt lines 42-50):
  - DeactivateSkill Skill_SupportDroneHealthRegen;
  - then a Conditional: either SpecialMove `GD_SupportDrone.Anims.Anim_ZeroHour`, or SpawnParticleSystem Digistruct_Completed_Part (DrawScale 0.5) followed by Behavior_Destroy;
  - plus PostAkEvent Ak_Play_Mon_Probe_Jet_End_Saint.

## 7. Health, shield and targeting

- **R7.1** No health, cannot be damaged.
  - `InteractiveObjectDefinition` class defaults: MaxHealth BaseValueConstant 0.0. bCanBeKilled, bCanTakeDirectDamage and bCanTakeRadiusDamage are unset, i.e. False.
  - IO_SupportDrone sets none of these. It sets `bTargetableByAI False` and `CollisionType COLLIDE_NoCollision`.
  - Script `WillowInteractiveObject.TakeDamage` only applies damage when `bCanTakeDirectDamage` (direct) or `bCanTakeRadiusDamage` (radius) is set.
  - **So Saint takes no damage, cannot be killed, and traces do not hit him.**
- **R7.2** No shield. WIO has no shield pool. "Part_Drone_Reflective_Shield_Small_On" is only a ParticleSystemComponent in his BodyComposition.
- **R7.3** Targetability:
  - Default__OzSupportDrone sets `bShouldBeTargetable True`.
  - `WillowInteractiveObject.IsTargetable` (exec `0x0114be10`) calls ITargetable slot +0x48 on Saint's interface table `0x016b8740`. That slot is `0x006489d0` = `mov eax,1; ret 4`, i.e. always TRUE.
  - Who reads `bTargetableByAI` is UNREAD.

## 8. HUD

- **R8.1** When instance data `'MySupportDrone'` is set on the action skill, `PersonalAssistActionSkill.SetInstanceData` stores `SupportDrone` and calls `EnabledSaintName(True)` (work/reports/tps_personalassist_script_partial.txt). `OnActionSkillEnded` calls `EnabledSaintName(False)`. `EnabledSaintName` calls `WGRI.InitNPCAlly(bEnable, ITargetable(SupportDrone))`.
- **R8.2** InitNPCAlly implementation `0x01178ae0`, reached through WGRI `vtbl+0x408` (out3.c). Server only.
  - Enable: `slot = vtbl+0x410(ally)` (FindAvailableNPCAllySlot), then `bIsNPCAllyEnabled[slot] = 1` (+0x2fd) and `NPCTargetableAllyPawn[slot] = ally` (+0x3b8).
  - Disable: `slot = vtbl+0x40c` (FindNPCAllyIndex), then clear both.
  - Then set bNetDirty and call `vtbl+0x414`.
- **R8.3** `HUDWidget_WorldSpace.UpdateNPCAllyIcons` (implementation `0x00e6e630`) loops **2 slots**. For each enabled slot it positions an `NPCAllyIcons[i]` world-space widget and sets its `"text"`, `"textWidth"` and `"textHeight"` from `WGRI.NPCAllyName[i]` (+0x3c8). **So TPS draws a world-space ally marker with a name over Saint.** Compass and HUD icons stay at the IOD default of 0 (IO_SupportDrone does not set them).
- **R8.4** The name: `OzSupportDrone.GetTargetName` takes the WIO name (`BalanceDefinitionState` → `ObjectGrade_SupportDrone.DefaultDisplayName = "Saint"`). When `Pawn(ActorToFollow)` has a non-empty HumanReadableName, it applies `Repl(Repl(WillowAIPawn.default.MasteredDisplayName, "%s", Name), "%n", TargetName)`. MasteredDisplayName is `%s's %n` (TPS Localization/INT/WillowGame.int `[WillowAIPawn]`). Result: **"\<PlayerName\>'s Saint"**. Whether `vtbl+0x414` copies this into NPCAllyName is UNREAD.

## 9. Heal beam and Skill_SupportDroneHealthRegen

- **R9.1** No native beam or particle (R1.5).
- **R9.2** The skill is activated by ActionSkill_AirPower `ServerActionKillActivated` → `[18] Behavior_ActivateSkill(Skill_SupportDroneHealthRegen)` with the default context, i.e. the skill owner (the player). It is deactivated in `ServerDestroySupportDrone`.
- **R9.3** Effect (cooked SkillDefinition):
  - `HealthPassiveRegenerationRate`, `TARGET_Self`, `MT_PostAdd`, BaseModifierValue {Constant 1.0, Init `GD_Enforcer_Skills.Misc.Init_SupportDrone_HealingRate`, Scale 1.0}.
  - The Init's ValueFormula is enabled, with Multiplier {1.0, Attribute `HealthMaxValue_Player`}, Level {Attribute `Att_SupportDrone_BaseHealingRate` = BaseValue **0.025**}, Power 1.0, and Offset unset (0).
  - The evaluator `0x00be6fa0` computes `(Level^Power + Offset) * Multiplier`. The default object's Formula string reads `Multiplier * ( Level^Power + Offset )`.
  - In `0x00bf37b0`, a BaseValueAttribute **replaces** the constant, and BaseValueMode 0 = `BASEVALUE_InitializationDefSetsBaseValue`.
  - **So: +0.025 × player max health is post-added to the health regen rate** (time unit: UNREAD).
- **R9.4** Gating: two SkillConstraints, each `OnFailure SKILL_Paused`, applied on activation, while active and while paused. HealthStateExpressionEvaluator::Evaluate is `0x00ecc990`.
  - `HealthStateExpressionEvaluator_0 {bHealthy}`: Pawn `vtbl+0x400`. For WillowPlayerPawn this is `0x0107f580`: not bDeleteMe, not `bIsInjured` (+0x1c4 mask 0x40000000), not `bIsDead` (+0x1c8 mask 1), and a WillowPlayerPawn flag at +0x121c mask 0x100000 clear.
  - `HealthStateExpressionEvaluator_1 {bUsePercentage, 1.0}`: TRUE when `Health / MaxHealth < 1.0`.
  - **So regen and beam run only while the player is alive, not in FFYL, and below full health.**
- **R9.5** The beam (skill BPD_0):
  - On `OnActivated` and `OnResumed`: `Behavior_FireBeam` after +0.01 s, with bLockTarget, SourceSocket **"Eye"**, TargetSocket **"SnapZoom"**, FiringMode `GD_ProbeShared.FiringModes.FireMode_ProbeShared_Shield` (EWWFT_Beam, PartSysTemplate `FX_MysteryMeat.Particles.GameData.Part_Drone_ShieldBeam`, Speed 500), DamageType `DmgType_Healing_Impact_NoDoT`.
  - On `OnPaused` and `OnDeactivated`: `Behavior_DestroyBeams`.
  - The beam targets `SkillInstigator` (the player). Its **source** Context is a `BVAR_InstanceData` variable whose name is empty; see UNREAD.
  - The same events trigger dialog `VOBD_PersonalAssistant_Start_BeginHeal`, latched by a bool that resets after 7.0 s.
  - `Behavior_FireBeam` is script and draws through the context's `ILightProjectileManagerOwner.GetLightProjMgrFor`, which both WillowPawn and WillowInteractiveObject implement.
  - The firing mode exists in BL2 under the same path (objindex: Ash_Combat, Fyrestone_Combat, and others).

## 10. Animation and sound (all data; no native selection)

- **R10.1** `IO_SupportDrone.SkeletalMeshComponent_365` uses `AnimTreeTemplate GD_SupportDrone.Anims.AnimTree_SupportDrone`, AnimSets `Anim_Co_WilhelmDrone.Anim_Wilhelm_Drone`, and Scale 0.3. The tree:
  - SpecialMoveBlend `Normal` → AnimNodeBlendBySpeed (Constraints [0, 12], BlendUp 0.15, BlendDown 0.45):
    - child 0 = AnimNodeSequence **`Idle_Support`** (looping);
    - child 1 = WillowAnimNodeBlendDirectional (bUseControllerLookDirection, BlendTime 0.15) over `Support_F`, `Support_B`, `Support_L`, `Support_R`.
  - The SkelControl list names bone **"Eye"**.
  - Special moves `Anim_Overcharge` and `Anim_ZeroHour` play on `SpecialMoveBlend`.
- **R10.2** The Velocity the blend-by-speed node presumably reads is written only by physCustom (R5). Saint himself has no sound component (Default__OzSupportDrone `SoundGroup None`). His sounds are graph events: Ak_Play_Mon_Probe_Jet_Digi_Start on enable, the Overcharge Nova event, the Energize zap, and the Jet_End_Saint event on destroy.

---

## UNREAD (not filled in)

1. **Heal-beam source.** `Behavior_FireBeam.Context <- variable #4 (BVAR_InstanceData, Name None, no Value tag; raw tags checked)`, whose "InstanceData Context" input is variable #3 = SkillInstigator. How a nameless instance-data variable resolves is native Gearbox behaviour-kernel code that was not located.
   - Hints, not proof: the spawner adds `MySupportDrone` (= Saint) to the player's instance data, and Saint's skeleton has a bone "Eye".
2. The time unit of `HealthPassiveRegenerationRate` (the resource-pool regen native), and how DesignerAttribute values resolve (`0x00bec710` / `0x00bec7b0`).
3. What WGRI `vtbl+0x414` writes into `NPCAllyName`; the icon art (HUDDef).
4. Who reads `bTargetableByAI` (AI target selection).
5. The run-time values of the BSS globals `0x01973690` (initial CurrentRotationToFollowOffset) and `0x01963320` (initial Velocity). They have no file data and no direct-address writer was found, so zero is likely but not proven.
6. Name of the WillowPlayerPawn flag at +0x121c mask 0x100000 used by bHealthy. The layout calculator is 8 bytes off in WillowPlayerPawn: computed size 0x1690 vs registered 0x1680. The nearest computed match is bIsAwaitingRespawn.
7. TPS natives behind AnimNodeBlendBySpeed and WillowAnimNodeBlendDirectional (which speed they read, how "controller look direction" behaves for an actor without a controller). Only the data was read.
8. Engine behaviour for a destroyed ActorToFollow before GC, whether `performPhysics` runs for a SimulatedProxy Saint on clients, and how components update after a direct Location write.
9. The internals of the WillowPlayerController view point (`0x0105f0e0`, cached camera); only its out-parameters are used.
10. `0x007e1f00` and `0x007e2170` are named EncroachingWorldGeometry and SingleLineCheck by their structure and trace flags (UE3 layout), not by a symbol.

Working files: scratch `re_saint/` (layout.py, physcustom.txt, wish.txt, chooseoffset.txt, setoffset.txt, findsock.txt, and ghidra/out1-5.c from a Ghidra project made in scratch from a copy of the TPS exe). Nothing outside the scratch dir was modified except this report.
