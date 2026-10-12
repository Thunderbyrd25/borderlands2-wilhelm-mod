"""
progression.py: how fast Wilhelm's trees fill. The Jack mod's three settings (by way of the Lawbringer mod's
progression.py, ported 2026-10-09 at the user's request), because the two games disagree:

TPS opens the next row of a tree after one point in its single-skill row, gives the action skill and the first point at
level 3, and stops at level 70 (68 points). BL2 wants five points in every row, starts at 5, and runs to 80 (76 points).
The rows live in the tree data (SkillTreeBranchDefinition.Tiers[2].PointsToUnlockNextTier: Wilhelm's trees have the
same shape as Jack's, a one-point third row); the level gate in three Startup objects every class shares, so it is
written only while Wilhelm is played (the gate section: the rule shared with the Jack mod).

What the Jack mod learnt the hard way and this keeps: settings load fires the change callback before the value updates
(no refund until settings_ready); the live tree's thresholds need syncing by hand; the recount waits for the tree to
settle after a load; the skill screen refuses a point below level 5 in UI code (shown level 5 while open); a cap mod
(Limitless) raising MaxGrade is followed. Not ported yet: co-op.
"""
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character

TAG = "[Enforcer] progression:"
SKILLS = "GD_Enforcer_Skills"
BRANCHES = (SKILLS + ".SkillTree.Branch_HunterKiller",
            SKILLS + ".SkillTree.Branch_CyberCommando",
            SKILLS + ".SkillTree.Branch_Dreadnought")
ACTION_SKILL_BRANCH = SKILLS + ".SkillTree.Branch_Actionskill_Enforcer"
SINGLE_POINT_TIER = 2          # the third tier of each tree: one point in TPS, five in BL2
BL2_FIRST_POINT_LEVEL = 5      # GD_Globals.Skills.INI_SkillPointsPerLevelUp's condition
TPS_TOTAL = 68                 # levels 3..70
TIER_CHOICES = ("1 point (TPS)", "5 points (BL2)")
LEVEL_CHOICES = ("3 (TPS)", "5 (BL2)")


def _info(msg: str) -> None:
    unrealsdk.logging.info(f"{TAG} {msg}")
    character.diag("progression: " + msg)


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _ours(pc) -> bool:
    return character.is_wilhelm(pc)


# ------------------------------------------------------------------ options
_tier_option = None
_level_option = None
_total_option = None
# mods_base loads saved settings by assigning option.value, which runs the change callback BEFORE the value updates
# (the Jack mod: a saved "5 points (BL2)" arrived as a change and every launch refunded the tree). Until __init__ calls
# settings_ready() after build_mod, a callback only applies, never refunds.
_settings_ready = False


def settings_ready() -> None:
    global _settings_ready
    _settings_ready = True


def _on_change(callback) -> dict:
    """mods_base 1.12 renamed on_change to on_change_anytime; older ones reject the new name (the Jack mod's diag)."""
    try:
        import inspect
        from mods_base import BoolOption
        name = "on_change_anytime" if "on_change_anytime" in inspect.signature(BoolOption).parameters else "on_change"
    except Exception:  # noqa: BLE001
        name = "on_change_anytime"
    return {name: callback}


def make_options() -> list:
    global _tier_option, _level_option, _total_option
    from mods_base import BoolOption, SpinnerOption
    _tier_option = SpinnerOption(
        "Single-point row", TIER_CHOICES[0], list(TIER_CHOICES),
        description="Points the single-skill rows need to open the next row. TPS 1, BL2 5. Raising it refunds.",
        **_on_change(lambda option, value: _tiers_changed(value)))
    _level_option = SpinnerOption(
        "Action skill level", LEVEL_CHOICES[1], list(LEVEL_CHOICES),
        description="Level of the first skill point and Wolf and Saint. TPS 3, BL2 5. Raising it refunds.",
        **_on_change(lambda option, value: _first_point_changed(value)))
    _total_option = BoolOption(
        "Pre-Sequel skill point total", False,
        description="Stop at 68 skill points, as in the Pre-Sequel. Off: Borderlands 2's 76.",
        **_on_change(lambda option, value: _recount_soon()))
    return [_tier_option, _level_option, _total_option]


def tier_points(choice: str | None = None) -> int:
    if choice is None:
        choice = _tier_option.value if _tier_option is not None else TIER_CHOICES[0]
    return 5 if choice == TIER_CHOICES[1] else 1


_level_forced: str | None = None


def first_point_level() -> int:
    choice = _level_forced if _level_forced is not None else (
        _level_option.value if _level_option is not None else LEVEL_CHOICES[1])
    return 3 if choice == LEVEL_CHOICES[0] else 5


def total_cap() -> int | None:
    return TPS_TOTAL if _total_option is not None and _total_option.value else None


# ------------------------------------------------------------------ Borderlands 2's level gate (shared)
# INI_SkillPointsPerLevelUp / INI_TotalSkillPointsForCurrentLevel (PlayerExperienceLevel >= 5) and the total's formula
# (level x 1 - 4) live in Startup and every class reads them. The Jack mod writes them for Jack, this for Wilhelm, and
# their values are the same (both level 3), so the two follow one rule (agreed with the Jack mod's session, 2026-10-07):
# 1. write ours only while our character is played, and write it again whenever the live values are not ours;
# 2. for any other character put the baseline back only when the live values are what we last wrote; that write
#    becomes "last written", so a restore can happen once and the other mod's next write stands;
# 3. take a changed value as the baseline (a text mod: Limitless) only while a stock character is played.
# Our character mods' name ids are PlayerNameId_<Name>; stock ones are GD_PlayerNameId.<Class>.
GATE_INITS = ("GD_Globals.Skills.INI_SkillPointsPerLevelUp",
              "GD_Globals.Skills.INI_TotalSkillPointsForCurrentLevel")
GATE_FORMULA = "GD_Globals.Skills.INI_TotalSkillPointsForCurrentLevelFormula"
STOCK_CLASSES = ("CharClass_Soldier", "CharClass_Siren", "CharClass_Mercenary", "CharClass_Assassin",
                 "CharClass_Mechromancer", "CharClass_LilacPlayerClass")
_baseline: tuple | None = None          # (condition level, formula multiplier, formula offset) for everyone else
_last_written: tuple | None = None
_gate_checked = 0.0


def modded_player(pc) -> bool:
    """Another character mod's character (or ours) is played: its name id is one of ours, not a stock one."""
    try:
        name_id = pc.PlayerReplicationInfo.CharacterNameIdDef
        return name_id is not None and name_id.Name.startswith("PlayerNameId_")
    except Exception:  # noqa: BLE001
        return True                     # cannot tell: adopt nothing


def _read_gate() -> tuple | None:
    try:
        init = _find("AttributeInitializationDefinition", GATE_INITS[0])
        formula = _find("AttributeInitializationDefinition", GATE_FORMULA)
        if init is None or formula is None:
            return None
        cond = int(init.ConditionalInitialization.ConditionalExpressionList[0].Expressions[0].ConstantOperand2)
        vf = formula.ValueFormula
        return cond, float(vf.Multiplier.BaseValueConstant), float(vf.Offset.BaseValueConstant)
    except Exception:  # noqa: BLE001
        return None


def points_per_level() -> float:
    return _baseline[1] if _baseline is not None and _baseline[1] > 0 else 1.0


def _write_gate(level: int, offset: float) -> str:
    """Both conditions and the formula's offset; read-modify-write (a struct out of an array is a copy)."""
    global _last_written
    done = 0
    for path in GATE_INITS:
        init = _find("AttributeInitializationDefinition", path)
        if init is None:
            continue
        try:
            ci = init.ConditionalInitialization
            lst = ci.ConditionalExpressionList
            entry = lst[0]
            exprs = entry.Expressions
            ex = exprs[0]
            if int(ex.ConstantOperand2) != level:
                ex.ConstantOperand2 = level
                exprs[0] = ex
                entry.Expressions = exprs
                lst[0] = entry
                ci.ConditionalExpressionList = lst
                init.ConditionalInitialization = ci
            done += 1
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error(f"{TAG} {path}: " + traceback.format_exc().splitlines()[-1])
    formula = _find("AttributeInitializationDefinition", GATE_FORMULA)
    if formula is not None:
        try:
            vf = formula.ValueFormula
            off = vf.Offset
            if float(off.BaseValueConstant) != float(offset):
                off.BaseValueConstant = float(offset)
                vf.Offset = off
                formula.ValueFormula = vf
            done += 1
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error(f"{TAG} {GATE_FORMULA}: " + traceback.format_exc().splitlines()[-1])
    _last_written = _read_gate()
    return f"first point at {level} (formula offset {offset:g}) on {done} of 3 objects"


def set_gate_for(is_ours: bool, why: str, modded: bool = True, force: bool = False) -> None:
    """`modded`: the character played is a character mod's (ours included); a stock one may carry a text mod's
    baseline. Checked once a second, or at once with `force` (a save load)."""
    global _baseline, _gate_checked
    now = time.monotonic()
    if now < _gate_checked and not force:
        return
    _gate_checked = now + 1.0
    live = _read_gate()
    if live is None:
        return                          # not resident yet
    if _baseline is None:
        # first sight: BL2's own gate unless a stock character shows something else (another character mod's gate
        # may be live at the menu; Limitless keeps its multiplier, which the gate never changes)
        _baseline = live if not modded else (BL2_FIRST_POINT_LEVEL, live[1], -live[1] * (BL2_FIRST_POINT_LEVEL - 1))
    if is_ours:
        level = first_point_level()
        want = (level, points_per_level(), -points_per_level() * (level - 1))
        if live != want:
            _info(f"gate: {_write_gate(level, want[2])} ({why})")
        return
    if live == _last_written or _last_written is None and live == _baseline:
        if live != _baseline and _last_written is not None:
            _info(f"gate: put back, {_write_gate(int(_baseline[0]), _baseline[2])} ({why}, another character)")
        return
    if not modded and live != _baseline:
        _info(f"gate: skill point formulas changed by another mod: {live} (was {_baseline}); following it")
        _baseline = live


def read_gate() -> str:
    return f"live {_read_gate()}, baseline {_baseline}, last written {_last_written}"


# ------------------------------------------------------------------ the skill screen below level 5
# Every gate the game models is open at level 3, but the skill SCREEN refuses a point below level 5 in UI code (the
# Jack mod, 2026-09-23). So it is shown level 5 while open, and the real level goes straight back on close.
_real_level = None


def _menu_open(pc) -> bool:
    try:
        return bool(pc.GetPlayerViewportClient().ViewportUI.bShowingMenu)
    except Exception:  # noqa: BLE001
        return True


def restore_level(why: str) -> None:
    global _real_level
    if _real_level is None:
        return
    level, _real_level = _real_level, None
    try:
        pc = get_pc()
        if pc is not None and pc.PlayerReplicationInfo is not None:
            pc.PlayerReplicationInfo.ExpLevel = level
            _info(f"skill tree: level back to {level} ({why})")
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.SkillTreeGFxObject:HandleOpen", Type.POST, hook_identifier="wilhelm_progression_open")
def _on_skill_screen_open(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    global _real_level
    try:
        pc = get_pc()
        if pc is None or not _ours(pc) or first_point_level() >= BL2_FIRST_POINT_LEVEL or _real_level is not None:
            return
        pri = pc.PlayerReplicationInfo
        level = int(pri.ExpLevel)
        if level >= BL2_FIRST_POINT_LEVEL or level < first_point_level():
            return
        _real_level = level
        pri.ExpLevel = BL2_FIRST_POINT_LEVEL
        _info(f"skill tree: showing the screen level {BL2_FIRST_POINT_LEVEL} instead of {level} while it is open")
    except Exception:  # noqa: BLE001
        _real_level = None


@hook("WillowGame.SkillTreeGFxObject:HandleClose", Type.PRE, hook_identifier="wilhelm_progression_close")
def _on_skill_screen_close(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    restore_level("screen closed")


# ------------------------------------------------------------------ the single-point row
_tiers_applied: str | None = None
_synced: str | None = None
_refund_owed = False


def apply_tiers(choice: str | None = None, force: bool = False) -> str:
    global _tiers_applied
    if choice is None:
        choice = _tier_option.value if _tier_option is not None else TIER_CHOICES[0]
    if _tiers_applied == choice and not force:
        return "unchanged"
    points = tier_points(choice)
    done = 0
    for path in BRANCHES:
        branch = _find("SkillTreeBranchDefinition", path)
        if branch is None:
            continue
        try:
            tiers = branch.Tiers
            if len(tiers) <= SINGLE_POINT_TIER:
                continue
            tier = tiers[SINGLE_POINT_TIER]
            if int(tier.PointsToUnlockNextTier) != points:
                tier.PointsToUnlockNextTier = points
                tiers[SINGLE_POINT_TIER] = tier
            done += 1
        except Exception:  # noqa: BLE001
            unrealsdk.logging.error(f"{TAG} {path}: " + traceback.format_exc().splitlines()[-1])
    if done == len(BRANCHES):
        _tiers_applied = choice
    return f"single-point row -> {points} point(s) on {done} of {len(BRANCHES)} trees"


def _tiers_changed(value: str) -> None:
    global _tiers_applied, _synced, _refund_owed
    if _settings_ready and tier_points(value) > tier_points(_tiers_applied):
        _refund_owed = True
    _tiers_applied = None
    _synced = None
    try:
        _info(apply_tiers(value))
    except Exception:  # noqa: BLE001
        pass


def _first_point_changed(value: str) -> None:
    """Raising the level can strand a build (points placed at 3, now owed only at 5): refund on the way up, recount on
    the way down (the Jack mod, 2026-09-23)."""
    global _level_forced, _gate_checked, _refund_owed, _synced
    before = first_point_level()
    _level_forced = str(value)
    _gate_checked = 0.0
    if _settings_ready and first_point_level() > before:
        _refund_owed = True
        _synced = None
    _recount_soon()


def reset_session() -> None:
    """A level change reloads the packages' cooked values; the tick re-applies."""
    global _tiers_applied, _synced, _settle, _max_grade_scanned, _max_grade_wait
    _max_grade_scanned = False
    _max_grade_wait = MAX_GRADE_SCAN_SECONDS
    _tiers_applied = None
    _synced = None
    _settle = None
    _points_before.clear()


_next_try = 0.0


def tiers_tick(pc) -> None:
    """The row rule onto the definitions, then the live tree, once per session (a try a second until resident)."""
    global _next_try, _synced, _refund_owed
    if _tiers_applied is not None and _synced == _tiers_applied:
        return
    now = time.monotonic()
    if now < _next_try:
        return
    _next_try = now + 1.0
    if _tiers_applied is None:
        r = apply_tiers()
        if _tiers_applied is None:
            return
        _info(r)
    if pc is None or pc.PlayerSkillTree is None or not _ours(pc):
        return
    if _refund_owed:                    # first: which tiers are open follows from what is spent
        _refund_owed = False
        _info(refund_tree(pc))
    _synced = _tiers_applied
    r = sync_live_tree(pc, "single-point row")
    if r != "live tree already matches":
        _info(r)


# ------------------------------------------------------------------ the live tree
def _state(fn, struct_name: str, out_name: str, **kwargs):
    """The *State getters take their out struct as an argument through this SDK."""
    try:
        blank = unrealsdk.make_struct(struct_name)
    except Exception:  # noqa: BLE001
        blank = None
    for attempt in ({**kwargs, out_name: blank}, kwargs):
        try:
            r = fn(**attempt)
        except Exception:  # noqa: BLE001
            continue
        return r[-1] if isinstance(r, tuple) else r
    return None


def _thresholds(branch_def) -> list:
    out, running = [], 0
    for tier in branch_def.Tiers:
        out.append(running)
        running += int(tier.PointsToUnlockNextTier)
    return out


def _branch_spend(tree) -> dict:
    out = {}
    for branch in tree.Branches:
        d = branch.Definition
        if d is None:
            continue
        try:
            st = _state(tree.GetBranchState, "SkillTreeBranchStateData", "OutBranchState", BranchDef=d)
            if st is not None:
                out[int(branch.Index)] = int(st.PointsSpentInBranch)
        except Exception:  # noqa: BLE001
            continue
    return out


def _open_branches(tree, spent: dict) -> dict:
    """A child branch is open once its parent is and the parent's spend covers the parent's tiers (the trees hang off
    the action skill's branch: its one point is Wolf and Saint)."""
    parent_of, needs = {}, {}
    for b in tree.Branches:
        try:
            idx = int(b.Index)
            parent = int(b.ParentBranchIndex)
            parent_of[idx] = parent if parent >= 0 else None
            needs[idx] = sum(int(t.PointsToUnlockNextTier) for t in b.Definition.Tiers) if b.Definition else 0
        except Exception:  # noqa: BLE001
            continue

    def is_open(idx, depth=0):
        parent = parent_of.get(idx)
        if parent is None or depth > 8:
            return True
        return is_open(parent, depth + 1) and spent.get(parent, 0) >= needs.get(parent, 0)

    return {idx: is_open(idx) for idx in parent_of}


def sync_live_tree(pc, why: str) -> str:
    """The controller's PlayerSkillTree keeps its own cumulative thresholds (BranchPointsToUnlockTier), worked out once
    at load: a changed rule needs them written in, and the tiers opened or shut by the branch's spend."""
    tree = pc.PlayerSkillTree if pc is not None else None
    if tree is None:
        return "no live tree yet"
    try:
        wanted = {int(b.Index): _thresholds(b.Definition) for b in tree.Branches if b.Definition is not None}
        spent = _branch_spend(tree)
        open_branch = _open_branches(tree, spent)
        tiers = tree.Tiers
        moved = opened = shut = 0
        for i in range(len(tiers)):
            tier = tiers[i]
            branch = int(tier.ParentBranchIndex)
            per_tier = wanted.get(branch)
            n = int(tier.TierNumber)
            if not per_tier or n >= len(per_tier):
                continue
            threshold = per_tier[n]
            unlocked = (open_branch.get(branch, True) and spent[branch] >= threshold) if branch in spent \
                else bool(tier.bUnlocked)
            if int(tier.BranchPointsToUnlockTier) == threshold and bool(tier.bUnlocked) == unlocked:
                continue
            moved += int(tier.BranchPointsToUnlockTier) != threshold
            opened += unlocked and not bool(tier.bUnlocked)
            shut += bool(tier.bUnlocked) and not unlocked
            tier.BranchPointsToUnlockTier = threshold
            tier.bUnlocked = unlocked
            tiers[i] = tier
    except Exception:  # noqa: BLE001
        return "live tree: " + traceback.format_exc().splitlines()[-1][:110]
    if not (moved or opened or shut):
        return "live tree already matches"
    return f"live tree ({why}): {moved} threshold(s) moved, {opened} tier(s) opened, {shut} shut"


def refund_tree(pc) -> str:
    """Tightening a rule can strand points in rows that no longer open: everything back (ResetSkillTree, free here),
    then the unspent count recomputed (ResetSkillTree does not hand points back)."""
    try:
        spent = int(pc.PlayerSkillTree.GetSkillPointsSpentInTree())
    except Exception:  # noqa: BLE001
        return "refund: " + traceback.format_exc().splitlines()[-1][:110]
    if spent <= 0:
        return "nothing spent, no refund needed"
    try:
        pc.ResetSkillTree(bIgnoreProficiencies=True, bIsCharacterLoad=False)
    except Exception:  # noqa: BLE001
        return "refund failed: " + traceback.format_exc().splitlines()[-1][:110]
    return f"rule tightened, {spent} point(s) cleared; " + recount_points(pc, "after the refund", force=True)


# ------------------------------------------------------------------ the total
_recount_at = 0.0
_last_recount: tuple | None = None
_settle: tuple | None = None
_settle_at = 0.0
SETTLE_SECONDS = 1.0
POINTS_TICK_SECONDS = 0.25
_points_tick_at = 0.0
_points_before: dict = {}


def earned_points(level: int) -> int:
    n = max(0, int(round(points_per_level() * (level - first_point_level() + 1))))
    cap = total_cap()
    return min(n, cap) if cap is not None else n


def _recount_soon() -> None:
    global _recount_at, _last_recount
    _recount_at = time.monotonic()
    _last_recount = None


def recount_points(pc, why: str, force: bool = False) -> str:
    """Unspent = earned under his rules - spent. The key carries the balance the engine shows: it recomputes its own
    uncapped count on a reload or a screen open, and that has to be caught again (the Jack mod, 2026-09-25)."""
    global _last_recount
    try:
        pri, tree = pc.PlayerReplicationInfo, pc.PlayerSkillTree
        if pri is None or tree is None:
            return "no tree yet"
        level = int(pri.ExpLevel)
        spent = int(tree.GetSkillPointsSpentInTree())
        have = int(pri.GeneralSkillPoints)
    except Exception:  # noqa: BLE001
        return "unreadable: " + traceback.format_exc().splitlines()[-1]
    want = max(0, earned_points(level) - spent)
    key = (level, spent, want, have)
    if have == want:
        _last_recount = key
        return f"level {level}: {spent} spent, {have} unspent, correct"
    if _last_recount == key and not force:
        return "already corrected"
    try:
        pri.GeneralSkillPoints = want
    except Exception:  # noqa: BLE001
        return "could not write GeneralSkillPoints: " + traceback.format_exc().splitlines()[-1]
    _last_recount = key
    cap = total_cap()
    msg = (f"{why}: level {level}, {spent} spent, {earned_points(level)} earned (first point at {first_point_level()}, "
           f"{'capped at ' + str(cap) if cap else 'uncapped'}); unspent {have} -> {want}")
    _info(msg)
    return msg


def points_tick(pc) -> None:
    """Four times a second: the gate for whoever is played, and for Wilhelm the unspent count, once the level and spend
    have held still for a second (a load puts the grades back after the tree exists: counting earlier hands every
    point out as unspent)."""
    global _settle, _settle_at, _points_tick_at
    now = time.monotonic()
    if now < _points_tick_at:
        return
    _points_tick_at = now + POINTS_TICK_SECONDS
    try:
        if _real_level is not None and not _menu_open(pc):
            restore_level("no menu on screen")
        ours = _ours(pc)
        set_gate_for(ours, "tick", modded_player(pc))
        if not ours or pc.Pawn is None:
            _settle = None
            return              # never another character's points (the Jack mod rewrote Gaige's once)
        pri, tree = pc.PlayerReplicationInfo, pc.PlayerSkillTree
        if pri is None or tree is None:
            _settle = None
            return
        key = (int(pri.ExpLevel), int(tree.GetSkillPointsSpentInTree()))
    except Exception:  # noqa: BLE001
        _settle = None
        return
    if key != _settle:
        _settle, _settle_at = key, now
        return
    if now - _settle_at < SETTLE_SECONDS:
        return
    recount_points(pc, "skill points")


# ------------------------------------------------------------------ skill caps raised by another mod
# Limitless raises every skill's MaxGrade with hotfixes keyed to the vanilla classes' packages, so his would stay at
# 5 while his points went up tenfold (the Jack mod, 2026-10-06): his tree skills follow the most common MaxGrade the
# running hotfixes set on skills that are not his.
MAX_GRADE_SCAN_SECONDS = 10.0
MAX_GRADE_WAIT_MAX = 60.0
MAX_GRADE_MIN_ENTRIES = 10
_max_grade_next = 0.0
_max_grade_target: int | None = None
_max_grade_orig: dict = {}
_max_grade_scanned = False      # applied for this save load (find_all on a timer = a hitch: the 1 s and 5 s lessons)
# The hotfix scan (find_all SparkServiceConfiguration + a parse of every value) ran at every save load and again every
# 10 s while his branches were not resident (2026-10-11 audit). Its answer is kept per map (_hotfix_key: the cached
# WillowGlobals path, a new one per level); while the branches are missing the retry backs off 10 -> 60 s and does not
# scan again.
_max_grade_wait = MAX_GRADE_SCAN_SECONDS
_hotfix = {"key": None, "target": None}


def _hotfix_max_grade() -> int | None:
    counts: dict = {}
    try:
        services = unrealsdk.find_all("SparkServiceConfiguration", exact=False)
    except Exception:  # noqa: BLE001
        return None
    for svc in services:
        try:
            values = list(svc.Values)
        except Exception:  # noqa: BLE001
            continue
        for v in values:
            v = str(v)
            if ",MaxGrade," not in v:
                continue
            parts = v.split(",")
            try:
                obj = parts[parts.index("MaxGrade") - 1]
                grade = int(float(parts[-1]))
            except (ValueError, IndexError):
                continue
            if obj.startswith(("GD_Wilhelm", "GD_Enforcer", SKILLS)) or grade <= 0:
                continue
            counts[grade] = counts.get(grade, 0) + 1
    if not counts:
        return None
    grade, n = max(counts.items(), key=lambda kv: kv[1])
    return grade if n >= MAX_GRADE_MIN_ENTRIES and grade != 5 else None


def max_grade_tick() -> None:
    global _max_grade_next, _max_grade_target, _max_grade_scanned, _max_grade_wait
    now = time.monotonic()
    if now < _max_grade_next:
        return
    _max_grade_next = now + MAX_GRADE_SCAN_SECONDS
    if _max_grade_scanned:
        return
    key = character.globals_path()
    if _hotfix["key"] != key:
        _hotfix.update(key=key, target=_hotfix_max_grade())
    target = _hotfix["target"]
    changed = found = 0
    for path in BRANCHES:
        branch = _find("SkillTreeBranchDefinition", path)
        if branch is None:
            continue
        try:
            for tier in branch.Tiers:
                for sk in tier.Skills:
                    if sk is None:
                        continue
                    found += 1
                    orig = _max_grade_orig.setdefault(sk._path_name(), int(sk.MaxGrade))
                    want = target if target is not None and orig > 1 else orig
                    if int(sk.MaxGrade) != want:
                        sk.MaxGrade = want
                        changed += 1
        except Exception:  # noqa: BLE001
            continue
    if found and (changed or target != _max_grade_target):
        _info("skill caps: " + (f"another mod sets skills to {target} points; his follow" if target is not None
                                else "back to his own") + f" ({changed} of {found} changed)")
    if found:
        _max_grade_target = target
        _max_grade_scanned = True
    else:
        _max_grade_next = now + _max_grade_wait          # his branches not resident yet: back off
        _max_grade_wait = min(MAX_GRADE_WAIT_MAX, _max_grade_wait * 2.0)


# ------------------------------------------------------------------ hooks
def frame_tick(pc) -> None:
    """From body's PlayerTick (merged into it 2026-10-11: one PlayerTick hook for the mod; the local player only)."""
    try:
        points_tick(pc)
        tiers_tick(pc)
        max_grade_tick()
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.WillowPlayerController:FinishSaveGameLoad", Type.PRE, hook_identifier="wilhelm_progression_load")
def _on_load(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Before the engine counts the loaded character's points: the gate for that character (the per-tick call alone
    left a window where the previous character's gate still stood, the Jack mod's finding)."""
    try:
        save = args.SaveGame
        cd = save.PlayerClassDefinition if save is not None else None
        set_gate_for(character.our_class(cd), "save load", cd is None or cd.Name not in STOCK_CLASSES, force=True)
        reset_session()
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.WillowPlayerController:OnExpLevelChange", Type.PRE, hook_identifier="wilhelm_progression_pre")
def _on_level_pre(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    try:
        if args.bNaturalLevelup and _ours(obj):
            _points_before[obj._path_name()] = int(obj.PlayerReplicationInfo.GeneralSkillPoints)
    except Exception:  # noqa: BLE001
        pass


@hook("WillowGame.WillowPlayerController:OnExpLevelChange", Type.POST, hook_identifier="wilhelm_progression_post")
def _on_level_post(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """After the engine's award: earned - spent (idempotent: OnExpLevelChange comes round again on a load with
    bNaturalLevelup still set, and adding the difference paid one level three times, the Jack mod, 2026-09-23)."""
    try:
        if not args.bNaturalLevelup or not _ours(obj):
            return
        before = _points_before.pop(obj._path_name(), None)
        pri = obj.PlayerReplicationInfo
        now = int(pri.GeneralSkillPoints)
        level = int(pri.ExpLevel)
        r = recount_points(obj, f"level {level}", force=True)
        if r == "no tree yet" and before is not None:
            delta = (earned_points(level) - earned_points(level - 1)) - (now - before)
            if delta:
                pri.GeneralSkillPoints = now + delta
            r = f"no tree to count against, added {delta} by hand"
        _info(f"level {level}: {r}")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error(f"{TAG} level-up hook: " + traceback.format_exc().splitlines()[-1])


def report(pc) -> list:
    lines = [f"gate: {read_gate()}", f"single-point row: {tier_points()} point(s) (applied: {_tiers_applied})",
             f"first point at {first_point_level()}, cap {total_cap()}"]
    try:
        pri, tree = pc.PlayerReplicationInfo, pc.PlayerSkillTree
        lines.append(f"level {int(pri.ExpLevel)}: {int(pri.GeneralSkillPoints)} unspent, "
                     f"{int(tree.GetSkillPointsSpentInTree())} spent, {earned_points(int(pri.ExpLevel))} earned")
    except Exception:  # noqa: BLE001
        lines.append("points unreadable")
    return lines


HOOKS = [_on_load, _on_level_pre, _on_level_post, _on_skill_screen_open, _on_skill_screen_close]
