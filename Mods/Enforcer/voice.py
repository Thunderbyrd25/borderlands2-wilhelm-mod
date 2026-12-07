"""
His voice, Wolf's and Saint's: what plays (diagnosis, 2026-10-07).

Every line any talker starts raises WillowDialogAct_Talk.TalkStarted / GearboxDialogAct_Talk.TalkStarted (script events,
the Jack mod's storylines cue); the ones whose AkEvent is his (Enforcer) or the drones' (PersonalAssistant) are logged
to enforcer_diag.log, at most LOG_LIMIT a session. `enforcer say <event tag>` fires one of his dialog events on his pawn
(the tag's object name, e.g. VOBD_PL_React_Kill_Streak), to hear a line on demand.
"""
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

OURS = ("Enforcer", "PersonalAssistant")
LOG_LIMIT = 60
_state = {"logged": 0, "last": None, "tags": {}}
ACTION_SKILL_LINE = "VOBD_PL_Start_Action_Skill"


QUIET_LOG = ("_PL_Start_Jump", "_PL_React_Land")


def _log_suffocation(talker, events) -> None:
    """Where his gasp comes from in BL2 (TPS's out-of-oxygen line; 2026-11-01: what fires it was not found in data)."""
    try:
        p = talker
        bits = []
        for label, fn in (("shield", lambda: f"{float(p.GetShieldStrength()):.0f}/{float(p.GetMaxShieldStrength()):.0f}"),
                          ("health", lambda: f"{float(p.GetHealth()):.0f}/{float(p.GetMaxHealth()):.0f}"),
                          ("sprinting", lambda: bool(p.bIsSprinting)), ("downed", lambda: bool(p.bIsInjured)),
                          ("falling", lambda: int(p.Physics) == 2)):
            try:
                bits.append(f"{label} {fn()}")
            except Exception:  # noqa: BLE001
                pass
        character.diag(f"voice: SUFFOCATION LINE {events[:2]} on {p.Name if p is not None else None}: "
                       + ", ".join(bits))
    except Exception:  # noqa: BLE001
        pass


def _talk(obj, talker) -> None:
    try:
        events = [d.TalkAkEvent.Name for d in obj.TalkData if d.TalkAkEvent is not None]
        if not any(o in e for e in events for o in OURS):
            return
        if any("Enforcer" in e for e in events):
            from . import cybercommando
            cybercommando.voice_line_started(talker)        # his cyborg filter, posted again before the line
        if any(e in SUFFOCATION_EVENTS for e in events):
            _log_suffocation(talker, events)                 # every time, with what was going on
            return
        if any(e.endswith(QUIET_LOG) for e in events):
            return                                           # jumps and landings filled the log's budget
        if _state["logged"] >= LOG_LIMIT:
            return
        key = (obj.Name, talker.Name if talker is not None else None)
        if _state["last"] == key:
            return                          # WillowDialogAct_Talk's and GearboxDialogAct_Talk's hooks both fire
        _state["last"] = key
        _state["logged"] += 1
        who = talker.Name if talker is not None else None
        character.diag(f"voice: {who} starts {events[:3]}" + (" (log limit reached)" if _state["logged"] == LOG_LIMIT
                                                                 else ""))
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.WillowDialogAct_Talk:TalkStarted", Type.PRE, hook_identifier="wilhelm_voice_started")
def _talk_started(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _talk(obj, args.InTalker)


@hook("GearboxFramework.GearboxDialogAct_Talk:TalkStarted", Type.PRE, hook_identifier="wilhelm_voice_started_gbx")
def _talk_started_gbx(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _talk(obj, args.InTalker)


def _tag(leaf: str):
    """A dialog event tag by object name: found once (find_all), then by its path."""
    path = _state["tags"].get(leaf)
    if path:
        try:
            return unrealsdk.find_object("WillowDialogEventTag", path)
        except ValueError:
            pass
    if leaf in _state["tags"]:
        return None                          # scanned already: no such tag
    tag = None
    for t in unrealsdk.find_all("WillowDialogEventTag"):    # once: every tag's path cached from the same scan
        _state["tags"].setdefault(t.Name, t._path_name())
        if t.Name == leaf:
            tag = t
    _state["tags"].setdefault(leaf, None)
    return tag


def trigger(pawn, leaf: str) -> bool:
    """Fire one of his dialog events on a pawn (his action skill's start line: our skill is Gaige's graph, which
    fires none of his lines)."""
    tag = _tag(leaf)
    comp = pawn.DialogComponent if pawn is not None else None
    if tag is None or comp is None:
        return False
    comp.TriggerEvent(tag, None)
    return True


def say(leaf: str) -> str:
    """Fire the dialog event tag named `leaf` on his pawn."""
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        return "no pawn"
    tag = _tag(leaf)
    if tag is None:
        return f"no WillowDialogEventTag named {leaf}"
    comp = pawn.DialogComponent
    if comp is None:
        return "his pawn has no DialogComponent"
    try:
        comp.TriggerEvent(tag, None)
        return f"fired {tag._path_name()} on {pawn.Name} (name tag {pawn.CurrentNameTag.Name if pawn.CurrentNameTag else None})"
    except Exception:  # noqa: BLE001
        return "TriggerEvent failed: " + traceback.format_exc().splitlines()[-1]


# His suffocation lines: TPS's out-of-oxygen gasps (GEN_React_LostO2, PL_Start_Breathing), loud and frequent in BL2,
# which has no oxygen ("Wilhelm randomly makes the loud gasping noises", 2026-11-01; the user: "the suffocating voice
# lines"). A setting, off by default: off, the dialog acts that play them have no sound event (restored when on). Data,
# not a hook: the acts are WilhelmCopy_GD_Cork_Dialog_Player's (DialogGroup_PL_Enforcer.WillowDialogAct_Talk_9: LostO2).
SUFFOCATION_EVENTS = ("Ak_Play_VOBD_Cork_Enforcer_GEN_React_LostO2", "Ak_Play_VOBD_Cork_Enforcer_PL_Start_Breathing")
SUFFOCATION_GROUP = "WilhelmCopy_GD_Cork_Dialog_Player.VOBD_Player_Enforcer.DialogGroup_PL_Enforcer"
# Where they come from (traced 2026-11-01): BL2's pain event (VOBD_GEN_React_Pain) goes to this switch on the damage
# type, whose one case is TPS's DmgType_Vacuum_Status (GD_Co_Vacuum: no such object in BL2, so None) -> the vacuum lines
# (Chance_9); "None of the Above" -> the pain lines (Chance_90). A hit whose damage type is None matched the missing
# vacuum type: the gasp in combat. Setting off: the vacuum case leads to the pain lines too.
PAIN_SWITCH = SUFFOCATION_GROUP + ".GearboxDialogAct_ObjectParameterSwitch_0"
VACUUM_LINES, PAIN_LINES = SUFFOCATION_GROUP + ".GearboxDialogAct_Chance_9", SUFFOCATION_GROUP + ".GearboxDialogAct_Chance_90"
_breathing = {"option": None, "acts": None, "applied": None}


def make_breathing_option():
    from mods_base import BoolOption
    from .customs import _on_change_kwarg

    def changed(_option, value) -> None:
        keep_suffocation_lines(bool(value))

    _breathing["option"] = BoolOption(
        "Suffocation voice lines", False, "On", "Off",
        description="Wilhelm's gasping for air (the Pre-Sequel's out-of-oxygen lines).", **_on_change_kwarg(changed))
    return _breathing["option"]


def _suffocation_acts() -> dict:
    """act path -> [(TalkData index, event path)]: found once (one scan of the talk acts), then by path."""
    if _breathing["acts"] is None:
        acts = {}
        for act in unrealsdk.find_all("WillowDialogAct_Talk"):
            try:
                if not act._path_name().replace(":", ".").startswith(SUFFOCATION_GROUP):
                    continue
                for i, d in enumerate(act.TalkData):
                    ev = d.TalkAkEvent
                    if ev is not None and ev.Name in SUFFOCATION_EVENTS:
                        acts.setdefault(act._path_name(), []).append((i, ev._path_name()))
            except Exception:  # noqa: BLE001
                continue
        if not acts:
            return {}                       # his dialog not loaded yet: looked for again later
        _breathing["acts"] = acts
    return _breathing["acts"]


def _route_pain(on: bool) -> int:
    sw = unrealsdk.find_object("GearboxDialogAct_ObjectParameterSwitch", PAIN_SWITCH)
    want = unrealsdk.find_object("GearboxDialogAct_Chance", VACUUM_LINES if on else PAIN_LINES)
    links = sw.OutputLinks[0].Links
    if len(links) and links[0] != want:
        links[0] = want
        return 1
    return 0


def keep_suffocation_lines(on=None) -> None:
    """From his 1 s tick and the setting: the acts' sound events off (setting off) or back (on)."""
    try:
        if on is None:
            opt = _breathing["option"]
            on = bool(opt is not None and opt.value)
        if _breathing["applied"] == on and _breathing["acts"] is not None:
            return
        acts = _suffocation_acts()
        if not acts:
            return                          # his dialog not loaded yet
        n = 0
        for path, entries in acts.items():
            act = unrealsdk.find_object("WillowDialogAct_Talk", path)
            for i, ev_path in entries:
                d = act.TalkData[i]
                want = unrealsdk.find_object("AkEvent", ev_path) if on else None
                if d.TalkAkEvent != want:
                    d.TalkAkEvent = want
                    n += 1
        n += _route_pain(on)
        _breathing["applied"] = on
        character.diag(f"voice: suffocation lines {'on' if on else 'off'} ({n} dialog links changed)")
    except Exception:  # noqa: BLE001
        character.diag("voice: suffocation lines failed: " + traceback.format_exc().splitlines()[-1])


HOOKS = [_talk_started, _talk_started_gbx]
