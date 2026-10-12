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


def _talk(obj, talker) -> None:
    if _state["logged"] >= LOG_LIMIT:
        return
    try:
        events = [d.TalkAkEvent.Name for d in obj.TalkData if d.TalkAkEvent is not None]
        if not any(o in e for e in events for o in OURS):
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


HOOKS = [_talk_started, _talk_started_gbx]
