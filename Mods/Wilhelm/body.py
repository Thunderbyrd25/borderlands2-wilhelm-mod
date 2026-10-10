"""
His body in play: the switch guard, the per-pawn customization check, and the `wilhelm` console command.

His body is a BodyComposition (56 attachments, docs/wilhelm-port.md): his parts are components of his pawn archetype,
chosen by instance-data switches (PowerFistActive, ShockAbsorbersActive, VengeanceCannonTrained; the status menu's
ViewingStatusMenu). Gate 1 found that BL2's native switch code (WillowPawn.ChangeInstanceDataSwitch,
Borderlands2.exe+0xd486a0 -> +0x8f83f0 -> +0x8ee2a0) indexes records built from pawn.BodyClass's attachments by every
live entry's BodyCompositionIndex - 1, and asserts ("i<ArrayNum", Array.h 605) when the pawn's BodyClass is not the
one its composition was built from. His class keeps his BodyClass (character.py: his own PawnArchetypePath, which
ApplyCharacterClassDefaults reads); the guard below blocks any flip that would still assert, and logs it.

    wilhelm status                 his class, package, pawn, body class and customizations
    wilhelm fist | legs | cannon [0|1]   flip an augmentation switch on your pawn (toggles without a value)
    wilhelm view                   third person on / off
    wilhelm unlocks                his reward keys, unlock items, slot machine and default unlocks
    wilhelm give <leaf> [level]    drop the unlock item of Skin_X / Head_X; pool:<leaf> rolls a BL2 reward pool
    wilhelm unlockall | lockall    every head and skin of his unlocked / back to the starting set (profile-wide)
    wilhelm menucam                the Quick Change / inventory camera heights now (menucam.py)
    wilhelm wolf [on|off]          every Wolf out and the spawn factory; off = Deathtrap again (for comparison)
    wilhelm audio [bind]           his DLC folder installed, his bank objects, his events bound (audio.py)
    wilhelm saint                  Saint's actor, distance, socket, movement and healing skill (saint.py)
    wilhelm level <n>              testing: the game's level-up until level n (5 = the action skill's skill point)
    wilhelm trace [secs]           every script call to Plugins/unrealsdk.calls.tsv for secs (20), for crashes
"""
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character, customs, cybercommando, dreadnought, elements, hud, hunterkiller, shields, menucam, package, reactions, rooting, saint, throw, wolf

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


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _tick(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    saint.frame(obj, float(args.DeltaTime))
    hud.frame(obj)
    throw.frame(obj)
    reactions.frame(obj)
    dreadnought.frame(obj)
    hunterkiller.frame(obj)
    shields.frame(obj)
    if character.is_wilhelm(obj):
        cybercommando.vc_frame(obj)
        cybercommando.dfa_frame(obj)
        elements.frame(obj)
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
            times.append((label, (time.perf_counter() - t0) * 1000.0))

        if package.loaded():
            timed("rooting", rooting.probe)
        timed("unlocks", lambda: customs.unlocks_tick(obj))
        timed("menucam", lambda: menucam.tick(obj))
        timed("wolf", lambda: wolf.tick(obj))
        timed("saint", lambda: saint.tick(obj))
        pawn = obj.Pawn
        if is_his_pawn(pawn):
            timed("pawn", lambda: customs.check_pawn(pawn))
            timed("cyber", lambda: cybercommando.tick(obj))
        _hitch_report(times)
    except Exception:  # noqa: BLE001
        _state["next_check"] = now + 10.0
        _log("tick: " + traceback.format_exc().splitlines()[-1])


def _hitch_report(times) -> None:
    """The 1 s tick's cost per step, logged when it is over 4 ms (at most once a minute): a once-a-second hitch with
    Wilhelm, 2026-10-07."""
    total = sum(ms for _, ms in times)
    now = time.monotonic()
    if total > 4.0 and now >= _state.get("hitch_logged", 0.0):
        _state["hitch_logged"] = now + 60.0
        character.diag("tick cost " + ", ".join(f"{k} {ms:.1f} ms" for k, ms in times) + f" (total {total:.1f} ms)")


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


def _command(line: str, cmd_len: int) -> None:
    words = line[cmd_len:].split()
    what = words[0].lower() if words else "status"
    try:
        if what == "status":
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
        elif what == "standin":
            _log(cybercommando.dress_all("console"))
        elif what == "hurtwolf":
            _log(hunterkiller.hurt_wolf(get_pc()))
        elif what == "digi":
            _log(saint.apply_digi_scale(float(words[1]) if len(words) > 1 else None))
        elif what == "say" and len(words) > 1:
            from . import voice
            _log("say: " + voice.say(words[1]))
        elif what in SWITCHES:
            _switch(what, words[1] if len(words) > 1 else None)
        elif what == "view":
            pc = get_pc()
            pc.SetBehindView(not pc.bBehindView)
            _log(f"third person {bool(pc.bBehindView)}")
        elif what == "unlocks":
            _log(customs.unlocks_status())
        elif what == "give" and len(words) > 1:
            _log(customs.give(get_pc(), words[1], int(words[2]) if len(words) > 2 else 1))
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
        elif what == "sound":
            _log("sound: " + _sound_probe(get_pc(), words[1] if len(words) > 1 else None))
        elif what == "saint":
            _log("saint: " + saint.status(get_pc()))
        elif what == "trace":
            _log("trace: " + _trace(float(words[1]) if len(words) > 1 else 20.0))
        elif what == "level" and len(words) > 1:
            _log("level: " + _level_up(get_pc(), int(words[1])))
        elif what == "unlockall":
            _log("unlockall: " + customs.unlock_all(get_pc()))
        elif what == "lockall":
            _log("lockall: " + customs.lock_all(get_pc()))
        else:
            _log("wilhelm status | fist | legs | cannon [0|1] | view | unlocks | give <Skin_X|Head_X|pool:Head2> [level]"
                 " | unlockall | lockall | saint | audio [bind]")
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


add_command("wilhelm", _command)

HOOKS = [_switch_guard, _tick]
