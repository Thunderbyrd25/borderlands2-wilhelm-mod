"""
His 1st-person punch with no gun out: TPS's default 1st-person hold picks Anims1st.WeaponAnim_Melee_Unarmed
("Melee_Unarmed", TPS's 1st_Person_Unarmed set) under a TPS-only "no weapon" check (OzInstanceDataExpressionEvaluator);
BL2 cannot evaluate it, so the build keeps only the armed entry and this swaps that entry's special move right before
each melee (WillowPlayerController.MeleeAttack reads the hold): unarmed when his pawn holds no weapon, armed otherwise.
3rd person needs nothing (his WeaponHold_Enforcer_Unarmed is picked by hold name). The hold is his alone
(GD_Enforcer_Streaming).
"""
import traceback

import unrealsdk
from mods_base import hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

HOLD = ("BodyWeaponHoldDefinition", "GD_Enforcer_Streaming.WeaponHolds1st.WeaponHold1st_Enforcer_Default")
ARMED = ("SpecialMove_FirstPerson", "GD_Enforcer_Streaming.Anims1st.WeaponAnim_Melee")
UNARMED = ("SpecialMove_FirstPerson", "GD_Enforcer_Streaming.Anims1st.WeaponAnim_Melee_Unarmed")
ENTRY = 1                     # WeaponActions[0].Actions[0] (BWA_Melee).Animations[1]: the unconditioned punch
# the swing's sounds are notifies on his 1st-person melee (Soldier_1st.Melee_Var2: the swing, then armour foley); in
# third person his arms do not animate, so the swing was silent (user, 2026-10-10): posted on his pawn there
SWING_SOUNDS = ("Ak_Play_wep_melee_Axton_swing", "Ak_Play_Foley_Armor")
SOUND_PATHS = {"Ak_Play_wep_melee_Axton_swing": "Ake_Wep_Melee.Ak_Play_wep_melee_Axton_swing",
               "Ak_Play_Foley_Armor": "Ake_Fol_Player.Ak_Play_Foley_Armor"}
_state = {"current": None, "logged": set()}


def _find(cls, path):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _set_punch(unarmed: bool) -> None:
    if _state["current"] == unarmed:
        return
    hold, move = _find(*HOLD), _find(*(UNARMED if unarmed else ARMED))
    if hold is None or move is None:
        return
    # read-modify-write down the struct arrays (each read is a copy)
    actions_top = hold.WeaponActions
    top = actions_top[0]
    actions = top.Actions
    melee = actions[0]
    anims = melee.Animations
    entry = anims[ENTRY]
    entry.SpecialMove = move
    anims[ENTRY] = entry
    melee.Animations = anims
    actions[0] = melee
    top.Actions = actions
    actions_top[0] = top
    hold.WeaponActions = actions_top
    _state["current"] = unarmed


@hook("WillowGame.WillowPlayerController:MeleeAttack", Type.PRE, hook_identifier="wilhelm_melee_punch")
def _melee(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        if not character.is_wilhelm(obj):
            return
        pawn = obj.Pawn
        _set_punch(pawn is not None and pawn.Weapon is None)
        if pawn is not None and bool(getattr(obj, "bBehindView", False)):
            for leaf in SWING_SOUNDS:
                ev = _find("AkEvent", SOUND_PATHS[leaf])
                if ev is not None:
                    pawn.PlayAkEvent(InSoundCue=ev, bNotReplicated=False)
    except Exception:  # noqa: BLE001
        if "fail" not in _state["logged"]:
            _state["logged"].add("fail")
            character.diag("melee: punch swap failed: " + traceback.format_exc().splitlines()[-1])


HOOKS = [_melee]
