"""
His body in play: the switch guard, the per-pawn customization check, and the `enforcer` console command.

His body is a BodyComposition (56 attachments, docs/wilhelm-port.md): his parts are components of his pawn archetype,
chosen by instance-data switches (PowerFistActive, ShockAbsorbersActive, VengeanceCannonTrained; the status menu's
ViewingStatusMenu). Gate 1 found that BL2's native switch code (WillowPawn.ChangeInstanceDataSwitch,
Borderlands2.exe+0xd486a0 -> +0x8f83f0 -> +0x8ee2a0) indexes records built from pawn.BodyClass's attachments by every
live entry's BodyCompositionIndex - 1, and asserts ("i<ArrayNum", Array.h 605) when the pawn's BodyClass is not the
one its composition was built from. His class keeps his BodyClass (character.py: his own PawnArchetypePath, which
ApplyCharacterClassDefaults reads); the guard below blocks any flip that would still assert, and logs it.

    enforcer status                 his class, package, pawn, body class and customizations
    enforcer fist | legs | cannon [0|1]   flip an augmentation switch on your pawn (toggles without a value)
    enforcer view                   third person on / off
    enforcer view probe             log the first-person eye (view location - pawn, above ground) and its inputs
    enforcer parts [fix]            every mesh component of his pawn and its attachments (mesh, hidden, owner-no-see,
                                    only-owner-see, depth group, parent; flags first-person leaks); fix re-dresses first
    enforcer unlocks                his reward keys, unlock items, slot machine and default unlocks
    enforcer give <leaf> [level]    drop the unlock item of Skin_X / Head_X; pool:<leaf> rolls a BL2 reward pool
    enforcer unlockall | lockall    every head and skin of his unlocked / back to the starting set (profile-wide)
    enforcer menucam                the Quick Change camera heights and his class's menu camera offset (menucam.py)
    enforcer menucam probe          log the next third-person menu camera (loc / rot / FOV, pawn, definition)
    enforcer wolf [on|off]          every Wolf out and the spawn factory; off = Deathtrap again (for comparison)
    enforcer audio [bind]           his DLC folder installed, his bank objects, his events bound (audio.py)
    enforcer dlc                    every DLC's audio packs: mapped by the DLC manager, open in the game (audio.py)
    enforcer saint                  Saint's actor, distance, socket, movement and healing skill (saint.py)
    enforcer jets [fix]             Wolf's / Saint's / the emitter pool's particle components (template, hidden, active,
                                    owner-only and foreground flags, emitters); fix resets those flags
    enforcer level <n>              testing: the game's level-up until level n (5 = the action skill's skill point)
    enforcer trace [secs]           every script call to Plugins/unrealsdk.calls.tsv for secs (20), for crashes
    enforcer perf [secs]            the mod's cost per part of its frame work, 1 s tick and hooks over secs (10)
    enforcer diag on|off            the "Diagnostic logging" setting (enforcer_diag.log)
    enforcer htk | recall           the Hard to Kill DoT gate / the recall hold and refund
    enforcer op                     his level, Overpower level and effective level, and the numbers that read them
                                    (skill damage, Vengeance Cannon, Laser Guided, Wolf / Saint): compare OP0 with OP10
    enforcer com ...                his class mods (classmods.py): status | setup | give <name|rarity|all> [level] |
                                    slots | card | pres | roll <pool> [times] [level] | rot <p> <y> <r>
    enforcer setup status | path <TPS folder> | build | check | remove | where
                                    his game files, built from the player's Pre-Sequel (setup.py / assets.py); check
                                    compares the Pre-Sequel's files with the release's; remove deletes DLC/Wilhelm
                                    (saves are kept)
    enforcer saves status | park | restore
                                    his saves parked outside SaveData while the mod is off (saves.py / savepark.py)

Dev-only subcommands (zone, saintfx, digiout, hurtwolf, dot) answer only in a dev install: sdk_mods/Enforcer/dev.txt
(Mods/deploy_dev.py writes it; a release never has it) or the environment variable ENFORCER_DEV=1.

`wilhelm ...` (the command's name before the mod became "Enforcer", 0.9.0) still runs the same handler.
"""
import os
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character, classmods, customs, cybercommando, diag, dreadnought, elements, hud, hunterkiller, menucam, package, progression, reactions, recall, rooting, saint, setup, shields, throw, wolf

SWITCHES = {"fist": "PowerFistActive", "legs": "ShockAbsorbersActive", "cannon": "VengeanceCannonTrained"}
_state = {"switches": {}, "blocked": {}, "next_check": 0.0}


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{character.TAG} {msg}")


def _path(obj) -> str:
    return obj._path_name() if obj is not None else "None"


def is_his_pawn(pawn) -> bool:
    try:
        return pawn is not None and _path(pawn.ObjectArchetype) == character.PAWN_ARCHETYPE
    except Exception:  # noqa: BLE001
        return False


def _switch_safe(pawn):
    """None when the native switch code would not assert; otherwise why it would."""
    try:
        count = len(pawn.BodyClass.BodyComposition.Attachments)
    except Exception as e:  # noqa: BLE001
        return f"the pawn's BodyClass is unreadable ({e})"
    high = []
    for e in pawn.InstanceDataState.Data:
        try:
            if int(e.BodyCompositionIndex) > count:
                high.append((str(e.Name), int(e.BodyCompositionIndex)))
        except Exception:  # noqa: BLE001
            continue
    if high:
        return (f"{len(high)} live entries have BodyCompositionIndex > {count} (the attachments of "
                f"{_path(pawn.BodyClass)}): {high[:6]}")
    return None


@hook("WillowGame.WillowPawn:ChangeInstanceDataSwitch", Type.PRE)
def _switch_guard(obj: UObject, args: WrappedStruct, ret, func: BoundFunction):
    """Every switch flip on his pawn, whoever makes it (the skills, the status menu): a flip the native code would
    assert on is blocked and logged; any other pawn, and any safe flip, goes through untouched."""
    if not is_his_pawn(obj):
        return None
    try:
        why = _switch_safe(obj)
    except Exception as e:  # noqa: BLE001
        why = f"safety check failed ({e})"
    if why is None:
        return None
    name = str(args.Switch)
    n = _state["blocked"].get(name, 0) + 1
    _state["blocked"][name] = n
    if n <= 3:
        _log(f"blocked {name} -> {int(args.NewValue)} (BL2's native switch code would assert): {why}")
    return Block


# The mod's one PlayerTick hook (progression's merged in, 2026-10-11). Only the local player's controller: a co-op
# host ticks one controller per player, and every part below ran once per player (co-op is not done yet; the parts
# that serve joined players will say so when it is). Each part is booked by `enforcer perf` (diag.run: one branch with
# the window closed).
@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _tick(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if obj != get_pc():
        return
    run = diag.run
    t_frame = time.perf_counter()
    diag.frame()
    # is_wilhelm answered once for the frame parts (three engine reads; dreadnought and elements asked it every frame
    # again, 2026-10-11 perf). Only inside this call: cleared before the 1 s parts and on any way out.
    his = character.is_wilhelm(obj)
    character.tick_memo(obj, his)
    try:
        run("frame setup", setup.poll)
        run("frame saint", saint.frame, obj, float(args.DeltaTime))
        run("frame hud", hud.frame, obj)
        run("frame throw", throw.frame, obj)
        run("frame reactions", reactions.frame, obj)
        run("frame dreadnought", dreadnought.frame, obj)
        run("frame hunterkiller", hunterkiller.frame, obj)
        run("frame shields", shields.frame, obj)
        run("frame progression", progression.frame_tick, obj)
        if his:
            run("frame recall", recall.frame, obj)
            run("frame posture", cybercommando.keep_posture, obj)
            run("frame cannon", cybercommando.vc_frame, obj)
            run("frame death from above", cybercommando.dfa_frame, obj)
            run("frame elements", elements.frame, obj)
    finally:
        character.tick_memo(None, False)
    diag.section("= frame total", t_frame)
    now = time.monotonic()
    if now < _state["next_check"]:
        return
    _trace_tick()
    _state["next_check"] = now + 1.0
    try:
        times = []

        def timed(label, fn):
            t0 = time.perf_counter()
            fn()
            ms = (time.perf_counter() - t0) * 1000.0
            times.append((label, ms))
            if diag.timing:
                diag._book("tick " + label, ms / 1000.0)

        package.retire_first_frame()
        if package.loaded():
            timed("rooting", rooting.probe)
        timed("unlocks", lambda: customs.unlocks_tick(obj))
        timed("menucam", lambda: menucam.tick(obj))
        timed("wolf", lambda: wolf.tick(obj))
        timed("saint", lambda: saint.tick(obj))
        timed("classmods", lambda: classmods.tick(obj))     # any character: libraries, pools, the Chronicler reward
        timed("fist", cybercommando.keep_fist_damage)      # any character: the host evaluates his punch
        pawn = obj.Pawn
        if is_his_pawn(pawn):
            timed("pawn", lambda: customs.check_pawn(pawn))
            timed("new picks", lambda: customs.new_picks_tick(pawn))
            timed("cyber", lambda: cybercommando.tick(obj))
        else:
            dreadnought.disarm()                            # Hard to Kill's gate hook: his sessions only
        if diag.timing:
            diag._book("= tick total (1 s)", sum(ms for _, ms in times) / 1000.0)
        _hitch_report(times)
    except Exception:  # noqa: BLE001
        _state["next_check"] = now + 10.0
        _log("tick: " + traceback.format_exc().splitlines()[-1])


def _hitch_report(times) -> None:
    """The 1 s tick's cost per step, logged when it is over 4 ms (at most once a minute): a once-a-second hitch with
    Wilhelm, 2026-10-07. Diagnostic logging only (2026-10-11): `enforcer perf` measures it on demand."""
    if not diag.enabled:
        return
    total = sum(ms for _, ms in times)
    now = time.monotonic()
    if total > 4.0 and now >= _state.get("hitch_logged", 0.0):
        _state["hitch_logged"] = now + 60.0
        diag.detail("tick cost " + ", ".join(f"{k} {ms:.1f} ms" for k, ms in times) + f" (total {total:.1f} ms)")


# One hook per projectile event for the whole mod (2026-10-11 audit: PostBeginPlay was hooked three times, Explode
# twice; every projectile in the level went through each). Same behaviour: each handler was independent of the others.
@hook("WillowGame.WillowProjectile:PostBeginPlay", Type.POST, hook_identifier="wilhelm_projectile_spawned")
def _projectile_spawned(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    cybercommando.capture_projectile(obj)          # a cannon shot / Death From Above blast being spawned right now
    hunterkiller.projectile_spawned(obj)           # Wolf's missiles (returns at once while he is not out)


@hook("WillowGame.WillowProjectile:Explode", Type.PRE, hook_identifier="wilhelm_projectile_explode")
def _projectile_explode(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        d = obj.Definition
        name = d.Name if d is not None else None
    except Exception:  # noqa: BLE001
        return
    if name == throw.WOLF_SPAWNER_LEAF:
        throw.on_burst(obj)                        # Wolf appears at his spawner's burst
    elif name == saint.SAINT_SPAWNER:
        saint.on_burst(obj)                        # Saint appears at his


def retire_all(why: str) -> str:
    """The mod turned off (2026-10-11): Wolf desummoned by his own AI flag (hunterkiller.desummon, as at a skill end),
    the action skill ended through the engine's expiry (recall.py's route), Saint's heal off and Saint destroyed, the
    painted enemy unpainted, the Hard to Kill gate off. Hooks are already off, so nothing here waits for a tick."""
    notes = []
    pc = get_pc()
    try:
        if pc is not None and pc.Pawn is not None and character.is_wilhelm(pc):
            w = hunterkiller._wolf(pc)
            if w is not None:
                hunterkiller.desummon(w, why)
                notes.append("Wolf desummoned")
            s = hunterkiller._live_skill(pc)
            if s is not None:
                s.StartTime = s.StartTime - (float(s.Duration) + 1.0)
                notes.append("action skill ended")
            saint._heal(pc, False)
            hunterkiller._unpaint()
    except Exception:  # noqa: BLE001
        notes.append("Wolf / skill: " + traceback.format_exc().splitlines()[-1])
    try:
        saint._state["skill_on"] = False
        if saint._known_saints():
            saint._destroy(why)
            notes.append("Saint destroyed")
    except Exception:  # noqa: BLE001
        notes.append("Saint: " + traceback.format_exc().splitlines()[-1])
    recall.reset()
    dreadnought.disarm()
    wolf.disarm()                                   # the patrol hooks' gate (wolf.set_patrol_gate)
    return ", ".join(notes) or "nothing out"


# ------------------------------------------------------------------ console
def _status() -> None:
    cd = character.class_def()
    _log(f"class {_path(cd)}: PawnArchetypePath {cd.PawnArchetypePath if cd else None}, EligibleUsage "
         f"{[u.Name for u in cd.EligibleUsage if u is not None] if cd else None}; package resident {package.loaded()}")
    head, skin = customs.defaults()
    _log(f"defaults: head {_path(head)}, skin {_path(skin)}")
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        _log("no pawn")
        return
    _log(f"pawn {pawn.Name} from {_path(pawn.ObjectArchetype)}; BodyClass {_path(pawn.BodyClass)}; is Wilhelm "
         f"{character.is_wilhelm(pc)}; switches {'safe' if _switch_safe(pawn) is None else 'UNSAFE: ' + _switch_safe(pawn)}")
    try:
        _log(f"head data {_path(pawn.HeadCustomizationData)}, skin data {_path(pawn.SkinCustomizationData)}")
    except Exception as e:  # noqa: BLE001
        _log(f"customization data unreadable: {e}")
    for attr in ("Mesh", "HeadMesh", "Arms"):
        try:
            c = getattr(pawn, attr)
            mats = [m.Name if m is not None else None for m in c.Materials]
            _log(f"  {attr}: {_path(c.SkeletalMesh)} overrides {mats}, draws {_path(c.GetMaterial(0))}")
        except Exception as e:  # noqa: BLE001
            _log(f"  {attr}: {e}")


def _switch(word: str, value) -> None:
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if not is_his_pawn(pawn):
        _log("your pawn is not Wilhelm's")
        return
    why = _switch_safe(pawn)
    if why is not None:
        _log(f"not flipping (BL2's native switch code would assert): {why}")
        return
    name = SWITCHES[word]
    new = (0 if _state["switches"].get(name, 0) else 1) if value is None else int(value)
    pawn.ChangeInstanceDataSwitch(Switch=name, NewValue=new)
    _state["switches"][name] = new
    _log(f"{name} -> {new}")


def _level_up(pc, target: int) -> str:
    """Testing: the game's own level-up (WillowPlayerController.ExpLevelUp, the Jack mod's progression test) until
    level `target`; level 5 gives the first skill point, the action skill's. ExpEarn did nothing from Python
    (2026-10-03: "3 -> 3")."""
    pri = pc.PlayerReplicationInfo if pc is not None else None
    if pri is None:
        return "no player"
    start = int(pri.ExpLevel)
    for _ in range(max(0, target - start)):
        pc.ExpLevelUp(bCheated=False)
    return f"{start} -> {int(pri.ExpLevel)}"


def _trace(seconds: float) -> str:
    """Every script call to Binaries/Win32/Plugins/unrealsdk.calls.tsv for `seconds` (the Jack mod's doppeltrace: dense
    enough that its tail is within a few dozen calls of a hard crash, where unrealsdk.log loses its last KBs)."""
    try:
        unrealsdk.hooks.log_all_calls(True)
    except Exception as e:  # noqa: BLE001
        return f"log_all_calls unavailable: {e}"
    _state["trace_until"] = time.monotonic() + seconds
    return f"all calls -> unrealsdk.calls.tsv for {seconds:.0f} s"


def _trace_tick() -> None:
    until = _state.get("trace_until")
    if until and time.monotonic() > until:
        _state["trace_until"] = None
        try:
            unrealsdk.hooks.log_all_calls(False)
        except Exception:  # noqa: BLE001
            pass
        _log("trace: window closed")


def _skills_report() -> None:
    """Every skill of his with a grade, and whether BL2 has it active now (for the skill pass: which TPS skills run
    natively once Wolf is a real pet)."""
    pc = get_pc()
    if pc is None:
        _log("skills: no controller")
        return
    tree, manager = pc.PlayerSkillTree, pc.GetSkillManager()
    rows = []
    for d in unrealsdk.find_all("SkillDefinition"):
        try:
            path = d._path_name()
            if not path.startswith("GD_Enforcer_Skills.") or d.Name.startswith("Default__"):
                continue
            grade = int(pc.GetSkillGradeByDef(d))
            active = bool(manager.IsSkillActive(SkillInstigator=pc, Definition=d))
            if grade or active:
                rows.append(f"{path.split('.', 1)[1]} grade {grade}{' ACTIVE' if active else ''}")
        except Exception:  # noqa: BLE001
            continue
    _log("skills: " + ("; ".join(sorted(rows)) or "none with a grade or active"))


DEV_COMMANDS = ("zone", "saintfx", "digiout", "hurtwolf", "dot")


def dev_mode() -> bool:
    """A dev install: the dev-only subcommands answer and show in the help."""
    return os.environ.get("ENFORCER_DEV") == "1" or os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev.txt"))


def _command(line: str, cmd_len: int) -> None:
    words = line[cmd_len:].split()
    what = words[0].lower() if words else "status"
    if what in DEV_COMMANDS and not dev_mode():
        what = "help"
    try:
        if what == "setup":
            from . import setup
            setup.command(words[1:])
        elif what == "saves":
            from . import saves
            saves.command(words[1:])
        elif what == "status":
            _status()
        elif what == "skills":
            _skills_report()
        elif what == "points":
            from . import progression
            for line in progression.report(get_pc()):
                _log(line)
        elif what == "digiout":
            from . import hunterkiller
            w = hunterkiller._wolf(get_pc())
            _log(saint.digistruct_out(w, float(words[1]) if len(words) > 1 else 3.0) if w is not None else "no Wolf out")
        elif what == "zone":
            from . import dreadnought
            pc = get_pc()
            vals = [float(w) for w in words[1:]]
            color = vals[0:3] if len(vals) >= 3 else None
            if color:
                dreadnought.RING_COLOR[:] = color
                dreadnought.PULSE_COLOR[:] = vals[3:6] if len(vals) >= 6 else [c * 1.5 for c in color]
            L, half = pc.Pawn.Location, float(pc.Pawn.CylinderComponent.CollisionHeight)
            _log(dreadnought.ring_at(pc.Pawn, (L.X, L.Y, L.Z - half), 12.0))
        elif what == "saintfx" and len(words) > 1 and words[1].startswith("m"):
            s = saint._current()
            k = int(words[1][1:])
            att = list(s.Mesh.Attachments) if s is not None else []
            if k >= len(att) or att[k].Component is None:
                _log(f"Saint's mesh attachment {k}: none")
            else:
                comp = att[k].Component
                hide = not bool(comp.HiddenGame)
                comp.SetHidden(hide)
                _log(f"Saint's mesh attachment {k} ({comp.Class.Name} at {att[k].BoneName}): "
                     + ("hidden" if hide else "shown"))
        elif what == "saintfx" and len(words) > 1:
            k = int(words[1])
            comp = saint._fx_comp(k)
            if comp is None:
                _log(f"Saint's body particle {k}: not playing")
            else:
                hide = not bool(comp.HiddenGame)
                comp.SetHidden(hide)
                _log(f"Saint's body particle {k} ({saint.BODY_FX[k][0].rsplit('.', 1)[-1]} at {saint.BODY_FX[k][1]}): "
                     + ("hidden" if hide else "shown"))
        elif what == "saintfx":
            s = saint._current()
            for k, fx in enumerate(saint.BODY_FX):
                _log(f"Saint's body particle {k}: {fx[0].rsplit('.', 1)[-1]} at {fx[1]}")
            if s is not None:
                for k, att in enumerate(s.Mesh.Attachments):
                    comp = att.Component
                    try:
                        what_ = comp.Class.Name if comp is not None else None
                        if comp is not None and comp.Class.Name == "ParticleSystemComponent":
                            what_ += f" {comp.Template.Name if comp.Template else None}"
                        elif comp is not None and "Light" in comp.Class.Name:
                            what_ += f" brightness {float(comp.Brightness):g}"
                        _log(f"Saint's mesh attachment m{k}: {what_} at {att.BoneName}")
                    except Exception:  # noqa: BLE001
                        continue
            if s is None:
                _log("no Saint out")
            else:
                for comp in s.Components:
                    try:
                        cls = comp.Class.Name
                        extra = ""
                        if cls == "ParticleSystemComponent":
                            extra = f" {comp.Template.Name if comp.Template else None} hidden {bool(comp.HiddenGame)}"
                        elif "Light" in cls:
                            extra = f" enabled {bool(comp.bEnabled)} brightness {float(comp.Brightness):g}"
                        _log(f"Saint component {comp.Name} [{cls}]{extra}")
                    except Exception:  # noqa: BLE001
                        continue
        elif what == "dot":
            from . import elements
            kind = words[1].lower() if len(words) > 1 else "fire"
            _log(elements.dot_self(get_pc(), kind))
        elif what == "coldwar":
            from . import elements
            arg = words[1].lower() if len(words) > 1 else "10"
            _log(elements.force() if arg == "force" else elements.watch(int(arg) if arg.isdigit() else 10))
        elif what == "standin":
            _log(cybercommando.dress_all("console"))
        elif what == "menudrone":
            from . import menudrones
            _log(menudrones.command(words[1:]))
        elif what == "parts":
            pawn = get_pc().Pawn
            if len(words) > 1 and words[1].lower() == "fix" and pawn is not None:
                cybercommando._dress_pawn(pawn, "console", force=True)
            for row in cybercommando.parts_report(pawn):
                _log("parts: " + row)
        elif what == "hurtwolf":
            _log(hunterkiller.hurt_wolf(get_pc()))
        elif what == "digi":
            _log(saint.apply_digi_scale(float(words[1]) if len(words) > 1 else None))
        elif what == "say" and len(words) > 1:
            from . import voice
            _log("say: " + voice.say(words[1]))
        elif what in SWITCHES:
            _switch(what, words[1] if len(words) > 1 else None)
        elif what == "view" and len(words) > 1 and words[1].lower() == "probe":
            for row in menucam.eye_probe(get_pc()):
                _log("view probe: " + row)
        elif what == "view":
            pc = get_pc()
            pc.SetBehindView(not pc.bBehindView)
            _log(f"third person {bool(pc.bBehindView)}")
        elif what == "unlocks":
            _log(customs.unlocks_status())
        elif what == "give" and len(words) > 1:
            _log(customs.give(get_pc(), words[1], int(words[2]) if len(words) > 2 else 1))
        elif what == "menucam" and len(words) > 1 and words[1].lower() == "probe":
            _log("menu camera " + menucam.arm_probe())
        elif what == "menucam":
            _log("menu cameras: " + menucam.status())
        elif what == "wolf" and len(words) > 1 and words[1] in ("on", "off"):
            wolf.set_enabled(words[1] == "on")
            _log(f"wolf: {words[1]} ({'his action skill spawns Wolf' if words[1] == 'on' else 'Deathtrap, for comparison'})")
        elif what == "wolf":
            _log("wolf: " + wolf.status(get_pc()) + "; rooting: " + rooting.status())
        elif what == "audio":
            from . import audio
            if len(words) > 1 and words[1] == "bind":
                audio.bind("console")
            _log("audio: " + audio.status())
        elif what == "dlc":
            from . import audio
            for row in audio.dlc_report():
                _log("dlc: " + row)
        elif what == "sound":
            _log("sound: " + _sound_probe(get_pc(), words[1] if len(words) > 1 else None))
        elif what == "saint":
            _log("saint: " + saint.status(get_pc()))
        elif what == "jets":
            for line in saint.jets(get_pc(), fix=len(words) > 1 and words[1] == "fix"):
                _log("jets: " + line)
        elif what == "trace":
            _log("trace: " + _trace(float(words[1]) if len(words) > 1 else 20.0))
        elif what == "perf":
            _log(diag.start(float(words[1]) if len(words) > 1 else 10.0))
        elif what == "diag" and len(words) > 1 and words[1] in ("on", "off"):
            diag.set_from_console(words[1] == "on")
        elif what == "diag":
            _log(f"diagnostic logging is {'on' if diag.enabled else 'off'}: enforcer diag on | off")
        elif what == "htk":
            _log(dreadnought.htk_status())
        elif what == "recall":
            _log("recall: " + recall.status())
        elif what == "melee":
            for row in cybercommando.melee_probe(get_pc()):
                _log("melee: " + row)
        elif what == "op":
            from . import oplevel
            for row in oplevel.probe(get_pc()):
                _log("op: " + row)
        elif what == "level" and len(words) > 1:
            _log("level: " + _level_up(get_pc(), int(words[1])))
        elif what == "com":
            classmods.command(words[1:])
        elif what == "icons":
            character.apply_art("console")
            for row in character.icons_report(get_pc()):
                _log("icons: " + row)
        elif what == "unlockall":
            _log("unlockall: " + customs.unlock_all(get_pc()))
        elif what == "lockall":
            _log("lockall: " + customs.lock_all(get_pc()))
        else:
            _log("enforcer status | setup <status|path|build|remove> | saves <status|park|restore> | fist | legs | cannon [0|1] | view | parts [fix] | unlocks"
                 " | give <Skin_X|Head_X|pool:Head2> [level] | unlockall | lockall | saint | audio [bind] | dlc | icons"
                 " | perf [secs] | diag on|off | htk | recall | op | melee | coldwar [n|force] | com <status|setup|give|roll|tubbycheck ...>"
                 + (" | dev: zone | saintfx [n|mN] | digiout [s] | hurtwolf | dot [kind]" if dev_mode() else ""))
    except Exception:  # noqa: BLE001
        _log("failed: " + traceback.format_exc())


def _sound_probe(pc, path) -> str:
    """Post one of his events and one of BL2's own on his pawn (not replicated: a replicated post on the local
    player's own pawn is inaudible, the Jack mod's finding) and report what the engine returned."""
    from . import audio
    pawn = pc.Pawn
    if pawn is None:
        return "no pawn"
    ours = None
    for ev in unrealsdk.find_all("AkEvent"):
        try:
            name = ev._path_name()
            if path and path.lower() in name.lower():
                ours = ev
                break
            if not path and name.endswith("Ak_Play_Cork_FX_Enforcer_PowerFist"):
                ours = ev
                break
        except Exception:  # noqa: BLE001
            continue
    theirs = None
    for ev in unrealsdk.find_all("AkEvent"):
        try:
            name = ev._path_name()
            if name.startswith("Ake_Wep_") and "Cork" not in name and not ev.Name.startswith("Default__"):
                theirs = ev
                break
        except Exception:  # noqa: BLE001
            continue
    out = []
    for label, ev in (("his", ours), ("BL2's", theirs)):
        if ev is None:
            out.append(f"{label}: no event found")
            continue
        try:
            got = pawn.PlayAkEvent(InSoundCue=ev, bNotReplicated=True, bStopWhenOwnerDestroyed=True)
            rb = ev.RequiredBank._path_name() if ev.RequiredBank is not None else None
            out.append(f"{label} {ev.Name} (ShortId {int(ev.ShortId) & 0xFFFFFFFF}, bank {rb}) -> {got}")
        except Exception as e:  # noqa: BLE001
            out.append(f"{label} {ev.Name}: {e}")
    return "; ".join(out) + f"; {audio.status()}"


add_command("enforcer", _command)
add_command("wilhelm", _command)      # the old name (the mod was "Wilhelm" before 0.9.0), same handler

HOOKS = [_switch_guard, _tick, _projectile_spawned, _projectile_explode]
