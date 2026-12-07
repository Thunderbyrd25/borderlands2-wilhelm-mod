"""
His class mods: TPS's twelve Enforcer COMs wired into BL2's item systems, plus the BL2-only slots (the Jack mod's
classmods.py, adapted 2026-10-10).

What GD_Wilhelm_SF carries (tools/wilhelm_gate.py COM_STARTUP, from TPS's Startup; tools/wilhelm_package.py renames):
the twelve ClassModDefinitions (GD_Wilhelm_ClassMods.A_Item_Enforcer), their 41 name parts, the seven balances and part
lists (GD_Wilhelm_ItemGrades.ClassMods), the six rarity pools (GD_Wilhelm_Itempools.ClassModPools), the power-core
mesh, physics and textures (Item_Wilhelm_ClassMods), the Legendary Enforcer's movement skill and the "+N Skill" / stat
card texts. TPS's Eridian Vanquisher is BL2's Slayer Of Terramorphous and the Celestial Enforcer the Legendary Enforcer
(object names in the package, texts and stats here). The rest is built here, at runtime, from those objects:

- the Holodome's Projector (fire rate and melee damage in TPS's laser fire rate and slam damage's place) and Chronicler
  Of Pandora (slag in its cryo's place; the reward of Digistruct Peak's "More History of Simulated Violence", as the
  Jack mod's Chronicler), both from TPS's numbers but none of TPS's DLC files (not every Pre-Sequel install has it);
- the three Tubby legendaries (BL2's Lobelia slot): Legendary Fighter, Legendary Blaster, Legendary Golem;
- the Tina-DLC alignment COM (BL2's Aster slot): Artificer and its eight alignments.

Then what BL2 needs, at the menu's DLC refresh / his package's load / a save's launch, and re-checked from body's 1 s
tick (the Jack mod's list):
1. RequiredPlayerClass / PlayerClassId -> his runtime class id; the id's per-class pools (Common..Slayer, Lobelia, Aster:
   BL2 substitutes each present class's own for the generic Pool_ClassMod_0x).
2. His pools in the two lists that hold one pool per class (tubbies, Tina's), weighted like the stock entries
   (_ensure_class_list_entry), and repaired right before a roll (the lists are rebuilt at every character load).
3. Materials: TPS's instances carry a static permutation no BL2 cache holds, so each definition gets an instance of
   BL2's Master_ClassMod_02 with TPS's parameters (classmods_looks.py), once Wilhelm is in play (the Jack mod's black
   Gaige body when they were built at DLC refresh).
4. Asset libraries: main-game (SKU 0) sublibraries at his fixed indices (sublibs.py): ItemTypes 124, ItemParts 12,
   Balance 162 (his customizations hold 123 and 161). A DLC item set would put the COMs behind a licence check no
   compat folder passes (the Jack mod, 2026-09-15).
5. The card's "+N Skill" and stat lines appended to BL2's global GD_AttributePresentation._AttributeList lists, put back
   when a text mod (UCP, Reborn) replaces them, before the save's items are made; their icons follow BL2's.
6. bRunEffectsAsSkill on every skill slot, and every slot a definition uses activated by its own AttributeSlotUpgrades
   (memory: COM slots need definition activation).

SAVE ORDER: a saved COM stores its definition, name part and balance as indices into the lists below (COM_ORDER,
_prefix_parts, BALANCE_ORDER). They are append-only: never reorder, rename or remove an entry once a release has it.

Console (body.py): enforcer com status | setup | give <name|rarity|all|pool:<leaf>> [level] | slots | card | roll <pool>
[times] [level] [pawn|none|both] | chain | tubbycheck [level] | pres [attr ...] | rot <pitch> <yaw> <roll>.
"""
import copy
import math
import random
import time
import traceback

import unrealsdk
from mods_base import get_pc, hook
from unrealsdk import construct_object
from unrealsdk.hooks import Type
from unrealsdk.unreal import BoundFunction, UObject, WrappedStruct

from . import character
from .classmods_looks import COM_LOOKS

TAG = character.TAG
CLASS_ID_PATH = f"{character.PACKAGE}.{character.CLASS_ID}"
CM = "GD_Wilhelm_ClassMods"
DEF_GROUP = CM + ".A_Item_Enforcer"
DEF = DEF_GROUP + ".ClassMod_Enforcer_"
PREFIX_GROUP = CM + ".Prefix_Enforcer"
IG = "GD_Wilhelm_ItemGrades"
BALANCE_GROUP = IG + ".ClassMods"
BAL = BALANCE_GROUP + ".BalDef_ClassMod_Enforcer"
POOL_GROUP = "GD_Wilhelm_Itempools.ClassModPools"
POOL = POOL_GROUP + ".Pool_ClassMod_Enforcer_"
SKILLS = "GD_Enforcer_Skills.SkillGradeModifiers."
PRES_SKILLS = "WilhelmCopy_GD_AttributePresentation.Skills_Enforcer."
PRES_STATS = "WilhelmCopy_GD_AttributePresentation.ClassMods_Only."
MAIN_LISTS = "GD_AttributePresentation._AttributeList"
COM_MASTER = "Common_Materials.Items.Master_ClassMod_02"
MAKERS = "GD_Manufacturers.Manufacturers."

# --- save order (append-only) -----------------------------------------------------------------------------------------
PACKAGE_COMS = ("Blaster", "Equalizer", "Fighter", "Golem", "Howitzer", "Mauler", "Mech", "Obliterator", "Scorcher",
                "Terminator", "Z_LegendaryEnforcer", "Z_SlayerOfTerramorphous")
ALIGNMENTS = ("TN", "LN", "CN", "LG", "CG", "NG", "LE", "CE", "NE")
BUILT_COMS = (("Projector", "Z_ChroniclerOfPandora", "Z_LegendaryFighter", "Z_LegendaryBlaster", "Z_LegendaryGolem")
              + tuple("Artificer" if a == "TN" else f"Artificer_{a}" for a in ALIGNMENTS))
COM_ORDER = PACKAGE_COMS + BUILT_COMS
PACKAGE_BALANCES = ("", "_01_Common", "_02_Uncommon", "_03_Rare", "_04_VeryRare", "_05_Legendary",
                    "_06_SlayerOfTerramorphous")
BUILT_BALANCES = ("_09_Projector", "_10_Chronicler", "_07_Lobelia_Fighter", "_07_Lobelia_Blaster", "_07_Lobelia_Golem",
                  "_08_Aster")
BALANCE_ORDER = PACKAGE_BALANCES + BUILT_BALANCES
PROJECTOR_PARTS = (("Prefix_Projector_00_Projector", "Projector"),
                   ("Prefix_Projector_01_MagicLantern", "Magic Lantern Projector"),
                   ("Prefix_Projector_02_Overhead", "Overhead Projector"),
                   ("Prefix_Projector_03_HighTech", "High Tech Projector"))
ALIGNMENT_NAMES = {"TN": "True Neutral", "LN": "Lawful Neutral", "CN": "Chaotic Neutral", "LG": "Lawful Good",
                   "CG": "Chaotic Good", "NG": "Neutral Good", "LE": "Lawful Evil", "CE": "Chaotic Evil",
                   "NE": "Neutral Evil"}
BUILT_PARTS = (tuple(p for p, _ in PROJECTOR_PARTS) + ("Prefix_ChroniclerOfPandora", "Prefix_LegendaryFighter",
               "Prefix_LegendaryBlaster", "Prefix_LegendaryGolem") + tuple(f"Prefix_Artificer_{a}" for a in ALIGNMENTS))

POOLS = {                            # PlayerClassIdentifierDefinition property -> pool leaf (after POOL)
    "CommonClassMods": "01_Common", "UncommonClassMods": "02_Uncommon", "RareClassMods": "03_Rare",
    "VeryRareClassMods": "04_VeryRare", "LegendaryClassMods": "05_Legendary",
    "SlayerOfTerramorphousClassMods": "06_SlayerOfTerramorphous",
    "LobeliaClassMods": "07_Lobelia",             # Tubby legendaries (UVHM pack 2 slot): -> _07_Lobelia_Rolls
    "AsterClassMods": "08_Aster",                 # Tina DLC alignment COMs
}
# the look (classmods_looks.py) each definition wears: a legendary the look of the COM it is named after (the Jack mod)
LOOK = {**{k: k for k in PACKAGE_COMS[:10]}, "Z_LegendaryEnforcer": "Celestial", "Z_SlayerOfTerramorphous": "Eridian",
        "Projector": "Projector", "Z_ChroniclerOfPandora": "Chronicler", "Z_LegendaryFighter": "Fighter",
        "Z_LegendaryBlaster": "Blaster", "Z_LegendaryGolem": "Golem",
        **{("Artificer" if a == "TN" else f"Artificer_{a}"): "Equalizer" for a in ALIGNMENTS}}

# --- attributes and formulas (BL2 Startup) ----------------------------------------------------------------------------
A_FIRE = "D_Attributes.Weapon.WeaponFireInterval"
A_ACC = "D_Attributes.AccuracyResourcePool.AccuracyMinValue"
A_MELEE = "D_Attributes.DamageSourceModifiers.InstigatedMeleeDamageModifier"
A_CLIP = "D_Attributes.Weapon.WeaponClipSize"
A_RELOAD = "D_Attributes.Weapon.WeaponReloadSpeed"
A_CRIT = "D_Attributes.GameplayAttributes.PlayerCriticalHitBonus"
I_WEAK = "GD_ClassMods.Misc.Init_StatBonus_Weak"
I_MED = "GD_ClassMods.Misc.Init_StatBonus_Medium"
I_MED_NEG = "GD_ClassMods.Misc.Init_StatBonus_Medium_Negative"
I_SKILL = "GD_ClassMods.Misc.Init_BaseSkillPointCalculation"
RF_ROOTSET = 0x4000
RF_DEAD = 0x0000200000000000 | 0x0000000200000000 | 0x8000 | 0x10000     # PendingKill | Unreachable | Begin/FinishDestroyed

_state = {"done": False, "next_try": 0.0, "full_at": 0.0, "materials": False, "laser_mode": None, "flag": None,
          "logged": set(), "reward_at": 0.0, "in_rewards": 0, "roll_repairs": 0}


def _log(msg: str) -> None:
    character.diag(f"class mods: {msg}")


def _log_once(key: str, msg: str) -> None:
    if key not in _state["logged"]:
        _state["logged"].add(key)
        _log(msg)


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:  # noqa: BLE001  not loaded is a normal answer
        return None


def _root(obj):
    try:
        if obj is not None and not int(obj.ObjectFlags) & RF_ROOTSET:
            obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
    except Exception:  # noqa: BLE001
        pass
    return obj


def _live(cls: str) -> list:
    """find_all minus class defaults and objects the engine has begun destroying (touching a previous map's lingering
    manager is a native crash, the Jack mod 2026-09-15)."""
    out = []
    for obj in unrealsdk.find_all(cls):
        try:
            if obj.Name.startswith("Default__") or int(obj.ObjectFlags) & RF_DEAD:
                continue
        except Exception:  # noqa: BLE001
            continue
        out.append(obj)
    return out


def _def(leaf: str):
    return _find("ClassModDefinition", DEF + leaf)


def _bal(suffix: str):
    return _find("ClassModBalanceDefinition", BAL + suffix)


def _pool(leaf: str):
    return _find("ItemPoolDefinition", POOL + leaf)


def _under(cls: str, outer, leaf: str, template=None):
    """`outer`.<leaf>, made as a copy of `template` the first time, the existing one afterwards (construct_object over an
    existing name reinitialises it, memory: construct_object reinitialises); rooted (a map's collection took the Jack
    mod's library objects)."""
    existing = _find(cls, f"{outer._path_name()}.{leaf}")
    if existing is not None:
        return existing
    obj = construct_object(cls, outer, leaf, 0, template) if template is not None else construct_object(cls, outer, leaf)
    return _root(obj)


def _in_package(cls: str, package_path: str, leaf: str, template=None):
    outer = _find("Package", package_path)
    if outer is None:
        raise ValueError(f"{package_path} not resident")
    return _under(cls, outer, leaf, template)


def _init(const: float, init_path, scale: float = 1.0):
    return unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=float(const), BaseValueAttribute=None,
                                 InitializationDefinition=_find("Object", init_path) if init_path else None,
                                 BaseValueScaleConstant=float(scale))


def _slot_named(d, name: str):
    return next((e for e in d.AttributeSlotEffects if str(e.SlotName) == name), None)


def _slot(like, name: str, attr, constraint=None, base=None, per=None, as_skill=None, modifier_from=None):
    """A copy of the slot struct `like` with what is given replaced (attribute and constraint are objects or paths)."""
    e = copy.copy(like)
    e.SlotName = name
    if attr is not None:
        e.AttributeToModify = _find("Object", attr) if isinstance(attr, str) else attr
    e.ConstraintAttribute = _find("Object", constraint) if isinstance(constraint, str) else constraint
    if modifier_from is not None:
        e.ModifierType = modifier_from.ModifierType
    if base is not None:
        e.BaseModifierValue = _init(*base)
    if per is not None:
        e.PerGradeUpgrade = _init(*per)
    if as_skill is not None:
        e.bRunEffectsAsSkill = as_skill
    return e


def _skill_slots(like, skills, per: float = 0.34) -> list:
    """Skill1..n: +grade in each of `skills` (GD_Enforcer_Skills.SkillGradeModifiers leaves), BL2's class-mod shape:
    Init_BaseSkillPointCalculation by level plus `per` a grade, run as a skill (memory: bRunEffectsAsSkill True)."""
    return [_slot(like, f"Skill{k + 1}", SKILLS + s, None, (0, I_SKILL, 1), (per, None, 1), True)
            for k, s in enumerate(skills)]


def _activate(d, grades: dict) -> None:
    """The definition's own AttributeSlotUpgrades: exactly these slot names, activated with these grades (a slot works,
    and makes a card line, only when the definition activates it: the Jack mod's cardlab, 2026-09-27)."""
    up = copy.copy(d.AttributeSlotUpgrades[0])
    out = []
    for name, grade in grades.items():
        u = copy.copy(up)
        u.SlotName = name
        u.GradeIncrease = int(abs(grade))
        u.bActivateSlot = grade >= 0          # a negative grade: listed, not activated (BL2's Aster TN PrimaryStatBonus02)
        out.append(u)
    d.AttributeSlotUpgrades = out


def _ui_lines(template_def, lines) -> list:
    """UIStatList entries [(attribute, constraint)] shaped like the template's first line."""
    src = list(template_def.UIStatList)
    out = []
    for attr, constraint in lines:
        e = copy.copy(src[0])
        e.Attribute = _find("Object", attr) if isinstance(attr, str) else attr
        e.ConstraintAttribute = _find("Object", constraint) if isinstance(constraint, str) else constraint
        out.append(e)
    return out


def _part(leaf: str, name: str, expressions_from=None):
    """A name part of ours (copy of the Legendary Enforcer's: no expressions, an empty graph)."""
    template = _find("ItemNamePartDefinition", f"{PREFIX_GROUP}.Prefix_LegendaryEnforcer")
    part = _in_package("ItemNamePartDefinition", PREFIX_GROUP, leaf, template)
    part.PartName = name
    part.Expressions = list(expressions_from.Expressions) if expressions_from is not None else []
    return part


def _new_def(leaf: str, template, prefixes: list, maker: str, flavour: str = ""):
    """A definition of ours from a template of ours: mesh, physics, card layout and part lists come along; its own graph,
    blurbs and class are cleared (the Jack mod's Chronicler build)."""
    d = _in_package("ClassModDefinition", DEF_GROUP, "ClassMod_Enforcer_" + leaf, template)
    d.PrefixList = prefixes
    d.BehaviorProviderDefinition = None
    d.ManufacturerOverride = _find("ManufacturerDefinition", MAKERS + maker)
    pres = []
    if flavour:
        t = _find("AttributePresentationDefinition", DEF + "Z_LegendaryEnforcer.AttributePresentationDefinition_2")
        p = _under("AttributePresentationDefinition", d, "Flavour", t)
        p.Attribute = None
        p.Description = flavour
        p.bDontDisplayNumber = True
        pres.append(p)
    d.CustomPresentations = pres
    return d


def _new_balance(suffix: str, template, defs: list, maker: str = ""):
    bal = _in_package("ClassModBalanceDefinition", BALANCE_GROUP, "BalDef_ClassMod_Enforcer" + suffix, template)
    bal.ClassModDefinitions = defs
    if len(defs) == 1:
        bal.InventoryDefinition = defs[0]      # a balance's own InventoryDefinition wins over the list (the Jack mod)
    bal.DlcItemSet = None
    if maker:
        try:
            makers = bal.Manufacturers
            if len(makers):
                e = makers[0]
                e.Manufacturer = _find("ManufacturerDefinition", MAKERS + maker)
                makers[0] = e
        except Exception:  # noqa: BLE001
            pass
    return bal


def _set_pool(pool, entries, min_stage="keep") -> None:
    """[(balance or pool, weight)] as the pool's BalancedItems (BL2's struct has no ProbabilityDisplayString: the Jack
    mod's TypeError, 2026-09-25)."""
    want = [(x._path_name(), float(w)) for x, w in entries]
    have = []
    for b in pool.BalancedItems:
        x = b.InvBalanceDefinition or b.ItmPoolDefinition
        have.append((x._path_name() if x is not None else None, float(b.Probability.BaseValueConstant)))
    if have != want:
        pool.BalancedItems = []
        for x, w in entries:
            is_pool = x.Class.Name.endswith("PoolDefinition")
            pool.BalancedItems.emplace_struct(ItmPoolDefinition=x if is_pool else None,
                                              InvBalanceDefinition=None if is_pool else x,
                                              Probability=_init(w, None), bDropOnDeath=True)
    if min_stage != "keep":
        try:
            pool.MinGameStageRequirement = min_stage
        except Exception:  # noqa: BLE001
            pass


# --- the BL2-slot extras: Projector, Tubby legendaries, Artificer ------------------------------------------------------
# Tubby legendaries (BL2's Lobelia slot; the user's spec, 2026-10-10). One balance each (the Jack mod's v75: a balance
# carries one manufacturer); all three Hyperion (user, 2026-10-11; were Bandit / Hyperion / Dahl). A saved COM names its
# balance and definition (BALANCE_ORDER, COM_ORDER), so the three still decode to their own items; one saved under the
# old maker is moved to Hyperion as its save loads (fix_saved_makers). Stats on the Jack mod's Tubby scaling (his Legendary Antagonist: cooldown base 0.1 of
# Init_StatBonus_Weak, 0.01 a grade, grade 4; skills +3 grades on the base skill points). Red flavour text: the card line
# Jack's Tubby COMs show (a CustomPresentations entry in BL2's red). The lines are the user's.
FLAVOUR_FIGHTER = "Hungry like the wolf."          # the user's lines (2026-10-11)
FLAVOUR_BLASTER = "Blinded by the light."
FLAVOUR_GOLEM = "Survival of the fittest."
TUBBIES = (  # leaf, template (his COM it is named after), name, maker, flavour, skills
    ("Z_LegendaryFighter", "Fighter", "Legendary Fighter", "Hyperion", FLAVOUR_FIGHTER,
     ("RollingThunder", "VenomBolts", "Afterburner", "Suppression", "AuxillaryTanks")),
    ("Z_LegendaryBlaster", "Blaster", "Legendary Blaster", "Hyperion", FLAVOUR_BLASTER,
     ("LezerFighter", "WelcomeToTheGunShow", "VenomBolts", "HyZ33TargetingScope", "Suppression")),
    ("Z_LegendaryGolem", "Golem", "Legendary Golem", "Hyperion", FLAVOUR_GOLEM,
     ("EmergencyResponse", "Heatsinks", "ManandMachine", "HazmatContainmentSystems", "HardToKill")),
)
# Artificer (BL2's Aster slot, Tina's alignment COMs; the user's spec): the Jack mod's Conjurer, which is BL2's Aster
# Mechromancer set with its skills swapped: the alignment decides the two stats, the balance's BL2 parts the rarity and
# how many of the three skills are in. Stats per alignment as the Conjurers (= BL2's): (attribute, base, init, per).
ARTIFICER_SKILLS = ("Escalation", "Suppression", "RapidReinforcement")
ARTIFICER_STATS = {
    "TN": ((A_CLIP, 1, I_MED, 0.01, 1.6), None),
    "LN": ((A_CLIP, 1, I_MED, 0.01, 1), (A_ACC, -0.1, I_MED_NEG, -0.01, 1)),
    "CN": ((A_CLIP, 1, I_MED, 0.01, 1), (A_FIRE, -0.1, I_MED_NEG, -0.01, 1)),
    "LG": ((A_RELOAD, 1, I_MED, 0.01, 1), (A_ACC, -0.1, I_MED_NEG, -0.01, 1)),
    "CG": ((A_RELOAD, 1, I_MED, 0.01, 1), (A_FIRE, -0.1, I_MED_NEG, -0.01, 1)),
    "NG": ((A_RELOAD, 1, I_MED, 0.01, 1), (A_CLIP, 1, I_MED, 0.01, 1)),
    "LE": ((A_CRIT, 1, I_MED, 0.01, 1), (A_ACC, -0.1, I_MED_NEG, -0.01, 1)),
    "CE": ((A_CRIT, 1, I_MED, 0.01, 1), (A_FIRE, -0.1, I_MED_NEG, -0.01, 1)),
    "NE": ((A_CRIT, 1, I_MED, 0.01, 1), (A_CLIP, 0.1, I_MED, 0.01, 1)),
}
# Projector (TPS's Holodome purple, Petunia's ClassMod_Enforcer_Projector; the user's spec): TPS's laser fire rate and
# slam damage become plain fire rate and melee damage. Its TPS numbers: fire rate on Init_StatBonus_Weak_Negative -0.01 a
# grade (the Blaster's slot, laser constraint off), slam 1 of Init_StatBonus_Medium +0.01 a grade, not as a skill;
# Emergency Response, Divert Power, Heatsinks; Dahl. TPS dropped it from the Holodome's purple pools: here it is one more
# purple in his very rare pool, as likely as each of the other ten (PROJECTOR_WEIGHT of that pool's one entry).
PROJECTOR_SKILLS = ("EmergencyResponse", "DivertPower", "Heatsinks")
PROJECTOR_WEIGHT = 0.1


def _build_projector() -> dict:
    blaster = _def("Blaster")
    parts = []
    for (leaf, name), src in zip(PROJECTOR_PARTS, blaster.PrefixList):   # Blaster's skill-rank rules pick the name
        parts.append(_part(leaf, name, src))
    d = _new_def("Projector", blaster, parts, "Dahl")
    psb, off, psb2 = (_slot_named(blaster, n)
                      for n in ("PrimaryStatBonus", "PrimaryStatBonus_Offhand", "PrimaryStatBonus02"))
    skill = _slot_named(blaster, "Skill1")
    d.AttributeSlotEffects = [_slot(psb, "PrimaryStatBonus", None, None, as_skill=True),
                              _slot(off, "PrimaryStatBonus_Offhand", None, None, as_skill=True),
                              _slot(psb2, "PrimaryStatBonus02", A_MELEE, None, (1, I_MED, 1), (0.01, None, 1), False)
                              ] + _skill_slots(skill, PROJECTOR_SKILLS)
    d.UIStatList = _ui_lines(blaster, [(A_FIRE, None), (A_MELEE, None)])
    _activate(d, {"PrimaryStatBonus": 0, "PrimaryStatBonus_Offhand": 0, "PrimaryStatBonus02": 0})
    bal = _new_balance("_09_Projector", _bal("_04_VeryRare"), [d])
    # `enforcer com give projector` gave the ten standard COMs (user 2026-10-12): the very rare template has no
    # Manufacturers of its own, so the spawn went through the base balance's (BalDef_ClassMod_Enforcer and its ten).
    # The Chronicler and Tubbies (legendary template, own Manufacturers) spawned right: the legendary balance's grade
    # list here too, Dahl, its grade naming the Projector itself
    try:
        bal.Manufacturers = list(_bal("_05_Legendary").Manufacturers)
        makers = bal.Manufacturers
        e = makers[0]
        e.Manufacturer = _find("ManufacturerDefinition", MAKERS + "Dahl")
        grades = list(e.Grades)
        for i, g in enumerate(grades):
            gm = g.GradeModifiers
            gm.CustomInventoryDefinition = d
            g.GradeModifiers = gm
            grades[i] = g
        e.Grades = grades
        makers[0] = e
    except Exception:  # noqa: BLE001
        _log_once("projector-makers", "Projector manufacturers: " + traceback.format_exc().splitlines()[-1])
    return {"defs": [d], "parts": parts, "balances": [bal]}


def _build_tubbies() -> dict:
    defs, parts, bals = [], [], []
    template_bal = _bal("_05_Legendary")
    for leaf, src_leaf, name, maker, flavour, skills in TUBBIES:
        src = _def(src_leaf)
        part = _part(f"Prefix_{leaf[2:]}", name)
        d = _new_def(leaf, src, [part], maker, flavour)
        skill = _slot_named(src, "Skill1")
        if src_leaf == "Fighter":          # cooldown rate: the Fighter's own slot, Jack's Antagonist grade 4
            stats = [copy.copy(_slot_named(src, "PrimaryStatBonus"))]
            grades = {"PrimaryStatBonus": 4}
            ui = [("D_Attributes.ActiveSkillCooldownResource.ActiveSkillCooldownConsumptionRate", None)]
        elif src_leaf == "Blaster":        # fire rate + accuracy, lasers only with the lasers mod (_laser_rule)
            stats = [_slot(_slot_named(src, n), n, None, None, as_skill=True)
                     for n in ("PrimaryStatBonus", "PrimaryStatBonus_Offhand", "PrimaryStatBonus02")]
            grades = {"PrimaryStatBonus": 4, "PrimaryStatBonus_Offhand": 4, "PrimaryStatBonus02": 4}
            ui = [(A_FIRE, None), (A_ACC, None)]
        else:                              # max health + health regeneration: the Golem's own slots
            stats = [copy.copy(_slot_named(src, n)) for n in ("PrimaryStatBonus", "PrimaryStatBonus02")]
            grades = {"PrimaryStatBonus": 1, "PrimaryStatBonus02": 1}
            ui = [("D_Attributes.HealthResourcePool.HealthMaxValue_Player", None),
                  ("D_Attributes.HealthResourcePool.HealthPassiveRegenerationRate", None)]
        d.AttributeSlotEffects = stats + _skill_slots(skill, skills)
        d.UIStatList = _ui_lines(_def("Golem"), ui)
        _activate(d, {**grades, **{f"Skill{k + 1}": 3 for k in range(len(skills))}})
        defs.append(d)
        parts.append(part)
        bals.append(_new_balance(f"_07_Lobelia_{src_leaf}", template_bal, [d], maker))
    return {"defs": defs, "parts": parts, "balances": bals}


def fix_saved_makers(save) -> str:
    """A loading save's Tubby COMs made under the old makers (Bandit Legendary Fighter, Dahl Legendary Golem) moved to
    their balance's maker (Hyperion): an item's maker outside its balance's Manufacturers list has no grade to read.
    character._fix_load_result, any class (his COMs can sit in anyone's backpack)."""
    if save is None:
        return ""
    want = {}
    for t in TUBBIES:
        bal = _bal(f"_07_Lobelia_{t[1]}")
        maker = _find("ManufacturerDefinition", MAKERS + t[3])
        if bal is not None and maker is not None:
            want[bal._path_name()] = maker
    if not want:
        return ""
    moved = []
    for field in ("ItemData", "LockerItemData"):
        try:
            items = getattr(save, field)
        except Exception:  # noqa: BLE001
            continue
        for i in range(len(items)):
            try:
                entry = items[i]
                dd = entry.DefinitionData
                bal = dd.BalanceDefinition
                maker = want.get(bal._path_name()) if bal is not None else None
                if maker is None or dd.ManufacturerDefinition == maker:
                    continue
                old = dd.ManufacturerDefinition.Name if dd.ManufacturerDefinition is not None else None
                dd.ManufacturerDefinition = maker
                entry.DefinitionData = dd
                items[i] = entry
                moved.append(f"{bal.Name} {old} -> {maker.Name}")
            except Exception:  # noqa: BLE001
                continue
    if moved:
        _log("saved Tubby COMs re-made: " + "; ".join(moved))
    return "; ".join(moved)


def _build_artificer() -> dict:
    src = _def("Equalizer")
    skill = _slot_named(src, "Skill1")
    stat_like = _slot_named(src, "PrimaryStatBonus02")             # MT_Scale, run as a skill
    defs, parts = [], []
    for a in ALIGNMENTS:
        leaf = "Artificer" if a == "TN" else f"Artificer_{a}"
        part = _part(f"Prefix_Artificer_{a}", f"{ALIGNMENT_NAMES[a]} Artificer")
        d = _new_def(leaf, src, [part], "Tediore")
        first, second = ARTIFICER_STATS[a]
        slots = [_slot(stat_like, "PrimaryStatBonus", first[0], None, (first[1], first[2], first[4]),
                       (first[3], None, first[4]), True)]
        ui = [(first[0], None)]
        if second is not None:
            slots.append(_slot(stat_like, "PrimaryStatBonus02", second[0], None, (second[1], second[2], second[4]),
                               (second[3], None, second[4]), True))
            ui.append((second[0], None))
        d.AttributeSlotEffects = slots + _skill_slots(skill, ARTIFICER_SKILLS)
        d.UIStatList = _ui_lines(src, ui)
        _activate(d, {"PrimaryStatBonus": 1, "PrimaryStatBonus02": 1 if second is not None else -1})
        defs.append(d)
        parts.append(part)
    bal = _new_balance("_08_Aster", _bal(""), defs)                 # BL2's AllParts: any rarity, BL2's skill parts
    bal.InventoryDefinition = None
    return {"defs": defs, "parts": parts, "balances": [bal]}


# --- Chronicler Of Pandora (the Jack mod's, 2026-09-27, with his skills) ----------------------------------------------
# TPS's Chronicler of Elpis for Wilhelm (Holodome, Petunia's ClassMod_Enforcer_Z_ChroniclerOfElpis): cryo chance, cryo
# damage, cryo status damage, shield capacity; Rolling Thunder, Escalation, Emergency Response, Divert Power, Hazmat
# Containment System. Slag in cryo's place: slag damage is BL2's InstigatedAmpDamageModifier; BL2 has no slag-only
# status chance, so the chance is the gun status-chance modifier constrained to slag guns (WeaponDamage_Is_Amp), and the
# status-damage line, with no slag meaning, is dropped (the Jack mod's choices). The card shows the chance through a twin
# slot on a designer attribute nothing reads (the card does not test constraints, and a copied plain stat would share its
# value resolver); the attribute is a copy of a local-scope designer attribute so its ContextResolverChain is not empty
# (an empty one crashed the Jack mod at equip, Borderlands2.exe+0xBF6787, 2026-09-28). The reward of "More History of
# Simulated Violence" (Digistruct Peak), Wilhelm only (_chronicler_reward).
CHRONICLER_LEAF = "Z_ChroniclerOfPandora"
CHRONICLER_NAME = "Chronicler Of Pandora"                      # capital O, as TPS's "Chronicler Of Elpis" (the Jack mod)
CHRONICLER_POOL = "Pool_ClassMod_Enforcer_10_Chronicler"
CHRONICLER_MISSION = "GD_Lobelia_TestingZone.M_TestingZoneRepeatable"
CHRONICLER_SKILLS = ("RollingThunder", "Escalation", "EmergencyResponse", "DivertPower", "HazmatContainmentSystems")
A_SLAG_CHANCE = "D_Attributes.Weapon.WeaponStatusEffectChanceModifier"
A_IS_SLAG = "D_Attributes.WeaponDamageType.WeaponDamage_Is_Amp"
A_SLAG_DAMAGE = "D_Attributes.DamageTypeModifers.InstigatedAmpDamageModifier"
A_SHIELD = "D_Attributes.ShieldResourcePool.ShieldMaxValue"
A_SHIELD_ON = "D_Attributes.Shield.ShieldIsEquipped"
I_SHIELD = "GD_Balance_HealthAndDamage.HealthAndDamage.Init_HealthBonusFromShields_Formula"
CARD_CHANCE_ATTR = "Wilhelm_ChroniclerSlagChance_Card"
CARD_ATTR_TEMPLATE = "GD_Shields.Misc.Att_ShieldNovaSize_Fire"
SLAG_CHANCE_PRES = "GD_AttributePresentation.Artifacts.AttrPresent_ArtifactInstigatedAmpDamageModifier"


def _build_chronicler() -> dict:
    template = _def("Z_LegendaryEnforcer")
    part = _part("Prefix_ChroniclerOfPandora", CHRONICLER_NAME)
    d = _new_def(CHRONICLER_LEAF, template, [part], "Dahl")
    stat = _slot_named(template, "PrimaryStatBonus02")             # MT_Scale
    skill = _slot_named(template, "Skill1")                        # MT_PostAdd
    transient = _find("Package", "Transient")
    card_attr = _find("DesignerAttributeDefinition", f"Transient.{CARD_CHANCE_ATTR}")
    if card_attr is None:
        card_template = _find("DesignerAttributeDefinition", CARD_ATTR_TEMPLATE)
        if card_template is not None:
            card_attr = _root(construct_object("DesignerAttributeDefinition", transient, CARD_CHANCE_ATTR, 0,
                                               card_template))
    shown = None
    # never hand the engine an attribute it cannot resolve; without the twin the chance works, only its card line is gone
    if card_attr is not None and list(card_attr.ContextResolverChain):
        shown = _slot(stat, "PrimaryStatBonus_Offhand", card_attr, None, (1, I_MED, 1), (0.01, None, 1), True, stat)
    slots = [_slot(stat, "PrimaryStatBonus", A_SLAG_CHANCE, A_IS_SLAG, (1, I_MED, 1), (0.01, None, 1), True, stat),
             _slot(stat, "PrimaryStatBonus02", A_SLAG_DAMAGE, None, (1, I_MED, 1), (0.01, None, 1), True, stat),
             # TPS's shield: 0.18 of the shield formula, 0.01 of it a grade (run as a skill, as the Jack mod's tested build)
             _slot(skill, "StatPenalty", A_SHIELD, A_SHIELD_ON, (0, I_SHIELD, 0.18), (0.01, I_SHIELD, 0.01), True, skill)]
    # the bullet list under the stats is every slot with bIncludeInFunStats, which the Skill1 template it is copied from
    # has: the card read "Shield Capacity" above "+4 Rolling Thunder Skill" (2026-11-01). The shield is a stat line only
    slots[-1].bIncludeInFunStats = False
    if shown is not None:
        slots.append(shown)
    # the base skill points alone: TPS's Chronicler gives +4 (the Jack mod: the template's 0.34 a grade made a fifth)
    slots += _skill_slots(skill, CHRONICLER_SKILLS, per=0)
    d.AttributeSlotEffects = slots
    d.UIStatList = _ui_lines(template, ([(card_attr, None)] if shown is not None else [])
                             + [(A_SLAG_DAMAGE, None), (A_SHIELD, None)])
    _activate(d, {str(e.SlotName): 0 for e in slots})
    bal = _new_balance("_10_Chronicler", _bal("_05_Legendary"), [d], "Dahl")
    pool = _in_package("ItemPoolDefinition", POOL_GROUP, CHRONICLER_POOL, _pool("05_Legendary"))
    _set_pool(pool, [(bal, 1)], None)                     # a reward in any mode
    return {"defs": [d], "parts": [part], "balances": [bal]}


# --- Slayer Of Terramorphous: BL2's stats (the user's spec; the Jack mod's Z_SlayerOfTerramorphous) ------------------
# Every BL2 Slayer has the same three stat slots (incendiary status damage, incendiary chance, max health; checked on all
# five, 2026-10-10), BL2's own name part, its skills at the item's grade (all slots activated at grade 0). TPS's Eridian
# Vanquisher's all-status chance and air control are TPS-only (None after the copy); its five skills stay.
BL2_SLAYER = "GD_ClassMods.A_Item_Soldier.ClassMod_Soldier_Z_SlayerOfTerramorphous"
BL2_SLAYER_PART = "GD_ClassMods.Prefix_Z_Legendary.Prefix_Z_SlayerOfTerramorphous"


def _slayer() -> str:
    d, bl2 = _def("Z_SlayerOfTerramorphous"), _find("ClassModDefinition", BL2_SLAYER)
    part = _find("ItemNamePartDefinition", BL2_SLAYER_PART)
    if d is None or bl2 is None or part is None:
        return "Slayer: BL2's template not resident"
    if len(d.PrefixList) == 1 and d.PrefixList[0] == part and _slot_named(d, "StatPenalty") is not None:
        return ""
    stats = [copy.copy(e) for e in bl2.AttributeSlotEffects if str(e.SlotName) in ("PrimaryStatBonus", "PrimaryStatBonus02",
                                                                                  "StatPenalty")]
    skills = [e for e in d.AttributeSlotEffects if str(e.SlotName).startswith("Skill")]
    d.AttributeSlotEffects = stats + skills
    d.UIStatList = list(bl2.UIStatList)
    d.PrefixList = [part]
    _activate(d, {**{str(e.SlotName): 0 for e in stats}, **{str(e.SlotName): 0 for e in skills}})
    return "Slayer Of Terramorphous: BL2's stats and name"


# --- Laser Focus's rule for the Legendary Blaster (cybercommando.keep_laser_sight) ------------------------------------
# With the lasers mod, its laser stats are lasers only: a copy of BL2's Weapon_Is_Shotgun on the lasers mod's weapon
# type value (WeaponTypeAttributeValueResolver.WeaponTypes[0]); without it, every weapon, as Laser Focus.
LASER_WT = ("WeaponTypeDefinition", "GD_Cork_Weap_Lasers.A_Weapons.WT_Dahl_Laser")
LASER_ATTR = "Wilhelm_Weapon_Is_Laser"


def _laser_attribute(wt):
    attr = _find("AttributeDefinition", f"Transient.{LASER_ATTR}")
    if attr is not None:
        return attr
    shotgun = _find("AttributeDefinition", "D_Attributes.WeaponType.Weapon_Is_Shotgun")
    if shotgun is None:
        return None
    attr = _root(construct_object("AttributeDefinition", _find("Package", "Transient"), LASER_ATTR, 0, shotgun))
    ctx = construct_object(shotgun.ContextResolverChain[0].Class.Name, attr, "Context", 0, shotgun.ContextResolverChain[0])
    val = construct_object(shotgun.ValueResolverChain[0].Class.Name, attr, "Value", 0, shotgun.ValueResolverChain[0])
    sel = val.WeaponTypes[0]
    sel.WeaponType = wt.WeaponType
    val.WeaponTypes[0] = sel
    attr.ContextResolverChain = [ctx]
    attr.ValueResolverChain = [val]
    return attr


def _laser_rule() -> str:
    d = _def("Z_LegendaryBlaster")
    if d is None:
        return ""
    wt = _find(*LASER_WT)
    mode = "lasers" if wt is not None else "all"
    if _state["laser_mode"] == mode:
        return ""
    constraint = _laser_attribute(wt) if wt is not None else None
    slots = d.AttributeSlotEffects
    for i in range(len(slots)):
        e = slots[i]
        if str(e.SlotName).startswith("PrimaryStatBonus"):
            e.ConstraintAttribute = constraint
            slots[i] = e
    ui = d.UIStatList
    for i in range(len(ui)):
        e = ui[i]
        e.ConstraintAttribute = constraint
        ui[i] = e
    if constraint is not None:
        _qualifier(constraint, "Laser", "AttrPresent_Weapon_Is_Laser_Wilhelm")
    _state["laser_mode"] = mode
    return "Legendary Blaster: " + ("lasers only (the lasers mod)" if constraint is not None else
                                     "every weapon (no lasers mod)")


def _qualifier(attr, text: str, leaf: str) -> None:
    """The card's qualifier for a constrained line ("+X% Laser Fire Rate"): read off the CONSTRAINT attribute's
    presentation in BL2's default list (the Jack mod's 'Hyperion')."""
    lst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.DefaultPresentationList")
    if lst is None or any(x is not None and x.Attribute == attr for x in lst.Attributes):
        return
    pres = _under("AttributePresentationDefinition", _find("Package", "Transient"), leaf)
    pres.Attribute = attr
    pres.Description = text
    lst.Attributes.append(pres)


# --- building and binding -------------------------------------------------------------------------------------------
_built: dict = {}


def _build_all() -> str:
    notes = []
    for label, fn in (("Projector", _build_projector), ("Chronicler", _build_chronicler), ("Tubbies", _build_tubbies),
                      ("Artificer", _build_artificer)):
        try:
            _built[label] = fn()
        except Exception:  # noqa: BLE001
            notes.append(f"{label} failed: " + traceback.format_exc().splitlines()[-1][:160])
    return "; ".join(notes)


def _all_defs() -> list:
    return [_def(leaf) for leaf in COM_ORDER]


def _all_balances() -> list:
    return [_bal(s) for s in BALANCE_ORDER]


def _prefix_parts() -> list:
    """Every name part of ours: the package's sorted by path (a rebuild cannot reorder them), then the runtime ones in
    BUILT_PARTS order. The save stores a part as its index here."""
    built = {f"{PREFIX_GROUP}.{leaf}" for leaf in BUILT_PARTS}
    pkg = []
    for obj in _live("ItemNamePartDefinition"):
        try:
            path = obj._path_name()
            if path.startswith(PREFIX_GROUP + ".") and path not in built:
                pkg.append((path, obj))
        except Exception:  # noqa: BLE001
            continue
    runtime = [_find("ItemNamePartDefinition", f"{PREFIX_GROUP}.{leaf}") for leaf in BUILT_PARTS]
    return [o for _, o in sorted(pkg, key=lambda x: x[0])] + runtime


def _asset_path_struct(obj, package_name: str):
    parts = obj._path_name().split(".")
    if parts[0] == package_name:
        parts = parts[1:]
    names = ["None"] * (6 - len(parts)) + parts[-6:]
    return unrealsdk.make_struct("NameBasedObjectPath", PathComponentNames=names, IsSubobjectMask=0)


def _sublibrary(package_name: str, leaf: str, lib_type: str, objects: list):
    sub = _in_package("PackageAssetSublibrary", package_name, leaf)
    sub.LibraryType = unrealsdk.find_class(lib_type)
    sub.CachedPackageName = package_name
    try:
        sub.Assets = [o._path_name() for o in objects]
    except Exception:  # noqa: BLE001
        pass
    sub.AssetPaths = [_asset_path_struct(o, package_name) for o in objects]
    return sub


# his fixed sublibraries (sublibs.py BLOCKS["Wilhelm"]): the customizations are ordinal 0 of ItemTypes and Balance
LIBRARY_CLAIMS = (("ItemTypes", 1, CM, "PackageAssetSublibrary_ClassModTypes", "ItemDefinition"),
                  ("ItemParts", 0, CM, "PackageAssetSublibrary_ClassModParts", "ItemPartDefinition"),
                  ("Balance", 1, IG, "PackageAssetSublibrary_ClassModBalances", "InventoryBalanceDefinition"))


def _join_libraries(defs, parts, balances) -> str:
    from . import sublibs
    objects = {"ItemTypes": defs, "ItemParts": parts, "Balance": balances}
    claims = [(lib, ordinal, _sublibrary(pkg, leaf, cls, objects[lib])) for lib, ordinal, pkg, leaf, cls in LIBRARY_CLAIMS]
    return "libraries: " + ", ".join(sublibs.claim_all("Wilhelm", claims))


def libraries_joined() -> bool:
    """One entry read per library (the customs' check; a find_all every few seconds was a 17-29 ms hitch)."""
    from . import sublibs
    for lib, ordinal, pkg, leaf, _cls in LIBRARY_CLAIMS:
        try:
            main = sublibs._find("PackageAssetLibrary", sublibs.LIBRARIES[lib][1])
            index = sublibs.index_of("Wilhelm", lib, ordinal)
            if main is None or len(main.Sublibraries) <= index or \
                    str(main.Sublibraries[index]).lower() != f"{pkg}.{leaf}".lower():
                return False
        except Exception:  # noqa: BLE001
            return False
    return True


def bind_class_id() -> str:
    """His class id's pools and every definition's / balance's class requirement."""
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if class_id is None:
        return "no class id"
    n = 0
    for prop, leaf in POOLS.items():
        pool = _pool(leaf)
        if pool is not None:
            setattr(class_id, prop, pool)
            n += 1
    m = 0
    for d in _all_defs():
        if d is not None:
            d.RequiredPlayerClass = class_id
            m += 1
    for b in _all_balances():
        if b is not None:
            try:
                b.PlayerClassId = class_id
                b.DlcItemSet = None          # never DLC content: the licence gate would refuse it
            except Exception:  # noqa: BLE001
                pass
    return f"{n} pools and {m} definitions bound to {class_id.Name}"


def _pools_bound() -> bool:
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    try:
        pool = class_id.VeryRareClassMods if class_id is not None else None
        return pool is not None and pool.Name == "Pool_ClassMod_Enforcer_04_VeryRare"
    except Exception:  # noqa: BLE001
        return False


def _build_pools() -> str:
    """The runtime pools: the tubby slot rolls one of three balances (the Jack mod's _07_Lobelia -> _07_Lobelia_Rolls),
    Tina's the Artificer balance; the Projector joins the very rare pool."""
    legendary, common, very_rare = _pool("05_Legendary"), _pool("01_Common"), _pool("04_VeryRare")
    rolls = _in_package("ItemPoolDefinition", POOL_GROUP, "Pool_ClassMod_Enforcer_07_Lobelia_Rolls", legendary)
    _set_pool(rolls, [(_bal(f"_07_Lobelia_{t[1]}"), 1) for t in TUBBIES], None)
    lobelia = _in_package("ItemPoolDefinition", POOL_GROUP, "Pool_ClassMod_Enforcer_07_Lobelia", legendary)
    gate = _find("Object", "GD_Lobelia_Itempools.Scheduling.GameStage_62")     # the stock tubby pools' UVHM gate
    _set_pool(lobelia, [(rolls, 1)], gate if gate is not None else "keep")
    aster = _in_package("ItemPoolDefinition", POOL_GROUP, "Pool_ClassMod_Enforcer_08_Aster", common)
    _set_pool(aster, [(_bal("_08_Aster"), 1)])
    proj = _bal("_09_Projector")
    items = very_rare.BalancedItems
    if proj is not None and not any(b.InvBalanceDefinition == proj for b in items):
        ref = items[0].Probability
        items.emplace_struct(ItmPoolDefinition=None, InvBalanceDefinition=proj,
                             Probability=unrealsdk.make_struct("AttributeInitializationData",
                                                               BaseValueConstant=float(ref.BaseValueConstant),
                                                               BaseValueAttribute=None,
                                                               InitializationDefinition=ref.InitializationDefinition,
                                                               BaseValueScaleConstant=PROJECTOR_WEIGHT),
                             bDropOnDeath=True)
    return "pools built"


def setup(force: bool = False) -> str:
    """Once per session, with his package resident and his class registered (and again from the tick if a check fails)."""
    if _state["done"] and not force:
        return "already done"
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if class_id is None:
        return "his class id is not registered yet"
    missing = [leaf for leaf in PACKAGE_COMS if _def(leaf) is None] + [s for s in PACKAGE_BALANCES if _bal(s) is None]
    if missing:
        return f"package objects missing: {missing}"
    notes = []
    note = _build_all()
    if note:
        notes.append(note)
    for label, fn in (("card fixes", _card_fixes), ("pools", _build_pools), ("class id", bind_class_id),
                      ("class lists", _ensure_class_lists), ("presentations", _presentations),
                      ("Chronicler card", _chronicler_presentations), ("laser rule", _laser_rule)):
        try:
            r = fn()
            if r:
                notes.append(r)
        except Exception:  # noqa: BLE001
            notes.append(f"{label} failed: " + traceback.format_exc().splitlines()[-1][:160])
    defs, balances, parts = _all_defs(), _all_balances(), _prefix_parts()
    if any(x is None for x in defs + balances + parts):
        notes.append(f"NOT joining the libraries (a saved index would move): definitions missing "
                     f"{[COM_ORDER[i] for i, d in enumerate(defs) if d is None]}, balances "
                     f"{[BALANCE_ORDER[i] for i, b in enumerate(balances) if b is None]}, name parts "
                     f"{sum(p is None for p in parts)}")
    else:
        try:
            notes.append(_join_libraries(defs, parts, balances))
        except Exception:  # noqa: BLE001
            notes.append("asset libraries failed: " + traceback.format_exc().splitlines()[-1][:160])
    _state["done"] = True
    how = "; ".join(notes)
    _log(how)
    return how


# --- card fixes, presentations, text-mod compatibility ----------------------------------------------------------------
def _card_fixes() -> str:
    """Definition edits applied at every setup (idempotent): the Legendary Enforcer's name, BL2's Slayer, every skill
    slot run as a skill (TPS shipped the Mauler's first and all three of the Mech's off: such a slot applies once at equip
    to whatever resolves then, so a kill skill never got its points; the Jack mod's v79), and the Blaster on every
    weapon (its TPS-only laser constraint is None after the copy; the card lines too)."""
    notes = []
    part = _find("ItemNamePartDefinition", f"{PREFIX_GROUP}.Prefix_LegendaryEnforcer")
    if part is not None and str(part.PartName) != "Legendary Enforcer":
        part.PartName = "Legendary Enforcer"
        notes.append("Celestial Enforcer -> Legendary Enforcer")
    note = _slayer()
    if note:
        notes.append(note)
    fixed = 0
    for d in _all_defs():
        if d is None:
            continue
        slots = d.AttributeSlotEffects
        for i in range(len(slots)):
            e = slots[i]
            if str(e.SlotName).startswith("Skill") and not e.bRunEffectsAsSkill:
                e.bRunEffectsAsSkill = True
                slots[i] = e
                fixed += 1
    if fixed:
        notes.append(f"{fixed} skill slots run as skills")
    blaster = _def("Blaster")
    if blaster is not None:
        for arr in (blaster.AttributeSlotEffects, blaster.UIStatList):
            for i in range(len(arr)):
                e = arr[i]
                if e.ConstraintAttribute is not None:
                    e.ConstraintAttribute = None
                    arr[i] = e
    return "card fixes: " + (", ".join(notes) if notes else "applied")


def _our_presentations() -> tuple:
    """(our skill presentations, our class-mod stat presentations), by path prefix. The scan of every presentation runs
    once; afterwards they are looked up by path (a find_all once a second was a visible hitch, memory: find_all per
    frame)."""
    paths = _state.get("pres_paths")
    if paths is None:
        skills, stats = [], []
        for obj in _live("AttributePresentationDefinition"):
            try:
                path = obj._path_name()
            except Exception:  # noqa: BLE001
                continue
            if path.startswith(PRES_SKILLS):
                skills.append(path)
            elif path.startswith(PRES_STATS):
                stats.append(path)
        if not skills:
            return [], []                  # his package is not in yet: scan again next time
        paths = _state["pres_paths"] = (sorted(skills), sorted(stats))
    found = tuple([o for o in (_find("AttributePresentationDefinition", p) for p in group) if o is not None]
                  for group in paths)
    return found


def _presentations() -> str:
    """Ours appended to BL2's global lists (the item card's lookup for a modified attribute): skills -> Default, class-mod
    stats -> ClassModOverride (TPS's split, the Jack mod's route)."""
    skills, stats = _our_presentations()
    added = 0
    for leaf, ours in (("DefaultPresentationList", skills), ("ClassModOverridePresentationList", stats)):
        dst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.{leaf}")
        if dst is None:
            return f"presentations: BL2's {leaf} not resident"
        have = {x._path_name() for x in dst.Attributes if x is not None}
        for x in sorted(ours, key=lambda o: o._path_name()):
            if x._path_name() not in have:
                dst.Attributes.append(x)
                added += 1
    return f"{added} presentations added to BL2's lists ({len(skills)} skills, {len(stats)} stats)"


def _presentations_missing() -> bool:
    """Our first skill presentation is gone from BL2's list: text mods replace the arrays whole (UCP 5 at the main menu
    took every stat line of Jack's off the cards, 2026-10-06)."""
    skills, _ = _our_presentations()
    dst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.DefaultPresentationList")
    if not skills or dst is None:
        return False
    first = sorted(skills, key=lambda o: o._path_name())[0]
    return not any(x is not None and x == first for x in dst.Attributes)


# Our stat presentations follow the icon of their nearest BL2 one: UCP 5 and Reborn give BL2's an Icon, and a card with
# any icon line switches to the table layout, where an icon-less line printed its number twice (the Jack mod, user
# 2026-10-06). Without such a mod BL2's have no icon and ours keep none.
_ICON_TEMPLATE_PREFIX = "GD_AttributePresentation.ClassMods_Only."
ICON_TEMPLATES = {
    PRES_STATS + "AttrPresent_WeaponSpread": "AttrPresent_AccuracyMinValue",
    PRES_STATS + "AttrPresent_AccuracyMaxValue": "AttrPresent_AccuracyMinValue",
    PRES_STATS + "AttrPresent_HealthPassiveRegenerationRate": "AttrPresent_HealthOnIdleRegenerationRate",
    PRES_STATS + "AttrPresent_InstigatedExplosiveDamageModifier": "AttrPresent_ExplosiveImpactDamageModifier",
    PRES_STATS + "AttrPresent_InstigatedIncendiaryDamageModifier": "AttrPresent_InstigatedIncendiaryStatusDamageModifier",
}
_number_orig: dict = {}


def _sync_icons() -> str:
    changed = []
    for ours_path, leaf in ICON_TEMPLATES.items():
        ours = _find("AttributePresentationDefinition", ours_path)
        tmpl = _find("AttributePresentationDefinition", _ICON_TEMPLATE_PREFIX + leaf)
        if ours is None or tmpl is None:
            continue
        try:
            orig = _number_orig.setdefault(ours_path, (bool(ours.bUseCustomNumberPlacement), bool(ours.bDontDisplayNumber)))
            want = str(tmpl.Icon)
            iconed = want not in ("", "None")
            placement = (False, bool(tmpl.bDontDisplayNumber)) if iconed else orig
            if str(ours.Icon) != want:
                ours.Icon = want
                changed.append(f"{ours_path.split('.')[-1]} -> {want}")
            if (bool(ours.bUseCustomNumberPlacement), bool(ours.bDontDisplayNumber)) != placement:
                ours.bUseCustomNumberPlacement, ours.bDontDisplayNumber = placement
                changed.append(f"{ours_path.split('.')[-1]} number " + ("BL2's" if iconed else "TPS's"))
        except Exception:  # noqa: BLE001
            continue
    return ("card icons: " + ", ".join(changed)) if changed else ""


def presentations_before_launch() -> str:
    """At LaunchSaveGame: an item works out its card lines once, when it is made (the Jack mod's UCP finding), so the
    lists are repaired before the save's inventory exists (text mods have run by then)."""
    if not _state["done"]:
        return "class mods not set up"
    notes = [_sync_icons()]
    if _presentations_missing():
        notes.append("presentations were replaced by another mod; " + _presentations() + "; "
                     + _chronicler_presentations())
        _state["laser_mode"] = None
        notes.append(_laser_rule())
    return "; ".join(n for n in notes if n) or "presentations in place"


def _chronicler_presentations() -> str:
    """The Chronicler's card: 'Slag' as the chance line's qualifier, a slag-damage line if no list has one, and the
    twin attribute's "Slag Chance" line (the Jack mod's; shared names with it are checked first, so with both mods
    installed each line is added once)."""
    notes = []
    default = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.DefaultPresentationList")
    override = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.ClassModOverridePresentationList")
    if default is None:
        return "Chronicler card: default list not resident"

    def listed(attr_name):
        return any(lst is not None and any(x is not None and x.Attribute is not None and x.Attribute.Name == attr_name
                                           for x in lst.Attributes) for lst in (override, default))
    transient = _find("Package", "Transient")
    is_slag = _find("Object", A_IS_SLAG)
    if is_slag is not None and not listed("WeaponDamage_Is_Amp"):
        pres = _under("AttributePresentationDefinition", transient, "AttrPresent_WeaponDamage_Is_Amp_Wilhelm")
        pres.Attribute = is_slag
        pres.Description = "Slag"
        default.Attributes.append(pres)
        notes.append("'Slag' qualifier added")
    if not listed("InstigatedAmpDamageModifier"):
        relic = _find("Object", SLAG_CHANCE_PRES)
        if relic is not None:
            default.Attributes.append(relic)
            notes.append("slag damage line added")
    card_attr = _find("DesignerAttributeDefinition", f"Transient.{CARD_CHANCE_ATTR}")
    src = _find("Object", SLAG_CHANCE_PRES)
    if card_attr is not None and src is not None and not listed(CARD_CHANCE_ATTR):
        pres = _under("AttributePresentationDefinition", transient, f"AttrPresent_{CARD_CHANCE_ATTR}", src)
        pres.Attribute = card_attr
        pres.Description = "Slag Chance"
        pres.bDontDisplayNumber = True
        default.Attributes.append(pres)
        notes.append("slag chance line added")
    return ("Chronicler card: " + ", ".join(notes)) if notes else ""


# --- materials (only once Wilhelm is in play) --------------------------------------------------------------------------
def ensure_materials(why: str = "") -> str:
    """One instance of BL2's class-mod master per look, the definitions' OverrideMaterial. Built the first time Wilhelm
    is in play (his save loading, his tick), never at the menu's DLC refresh: built there in the Jack mod, Gaige's body
    on the character-select cliff rendered black for players without the Ultra HD pack (2026-09-24)."""
    if _state["materials"]:
        return "already built"
    if time.monotonic() < _state.get("materials_retry", 0.0):
        return "failed a moment ago"
    master = _find("Material", COM_MASTER)
    if master is None or any(_def(leaf) is None for leaf in COM_ORDER):
        return "class-mod master or definitions not resident"
    holder = _find("Package", "Transient")
    made = {}
    try:
        for look, params in COM_LOOKS.items():
            mic = _under("MaterialInstanceConstant", holder, f"MI_WilhelmCOM_{look}")
            mic.SetParent(master)
            for name, value in params["scalars"].items():
                mic.SetScalarParameterValue(ParameterName=name, Value=float(value))
            for name, (r, g, b, a) in params["vectors"].items():
                mic.SetVectorParameterValue(ParameterName=name, Value=unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
            for name, path in params["textures"].items():
                tex = _find("Texture2D", path)
                if tex is not None:
                    mic.SetTextureParameterValue(ParameterName=name, Value=tex)
            made[look] = mic
        n = 0
        for leaf in COM_ORDER:
            d = _def(leaf)
            if d is not None and LOOK.get(leaf) in made:
                d.OverrideMaterial = made[LOOK[leaf]]
                n += 1
    except Exception:  # noqa: BLE001
        note = "materials failed: " + traceback.format_exc().splitlines()[-1][:160]
        _state["materials_retry"] = time.monotonic() + 60.0
        _log(note)
        return note
    _state["materials"] = True
    note = f"{len(made)} runtime materials on {n} definitions ({why or 'on demand'})"
    _log(note)
    return note


# --- the tubby and Tina lists (the Jack mod's, 2026-09-25/26) ---------------------------------------------------------
# Tubbies roll GD_Itempools.Runnables.Pool_ChubbieUniques, whose heaviest entry is Pool_ClassMod_Lobelia_All; that list
# is empty on disk and the game fills it at runtime with the stock classes' pools, each weighted by a class check
# (PlayerClassAttributeValueResolver) times a class drop weight (ClassDropWeightValueResolver), so an entry only weighs
# anything when that class plays. A runtime class's pool never joins: his is added with a weight of the same shape built
# for his class id. Tina's Pool_ClassMod_00_Aster lists the six classes' pools at a plain 1 each; his gets a copy.
LOBELIA_ALL = "GD_Lobelia_Itempools.ClassModPools.Pool_ClassMod_Lobelia_All"
ASTER_LIST = "GD_Aster_ItemPools.ClassModPools.Pool_ClassMod_00_Aster"
CLASS_LISTS = (("lobelia", LOBELIA_ALL, "Pool_ClassMod_Enforcer_07_Lobelia", "Wilhelm_LobeliaWeight"),
               ("aster", ASTER_LIST, "Pool_ClassMod_Enforcer_08_Aster", "Wilhelm_AsterWeight"))


def _class_weight(class_id, template, name: str):
    existing = _find("AttributeInitializationDefinition", f"Transient.{name}")
    if existing is not None:
        return existing
    init = _root(construct_object("AttributeInitializationDefinition", _find("Package", "Transient"), name, 0, template))

    def attribute(attr_name, source, ctx_cls, val_cls):
        attr = construct_object("AttributeDefinition", init, attr_name, 0, source)
        ctx = construct_object(ctx_cls, attr, f"{ctx_cls}_0")
        val = construct_object(val_cls, attr, f"{val_cls}_0")
        val.PlayerClassId = class_id
        attr.ContextResolverChain = [ctx]
        attr.ValueResolverChain = [val]
        return attr

    formula = template.ValueFormula
    init.ValueFormula.Multiplier.BaseValueAttribute = attribute(
        "IsWilhelm", formula.Multiplier.BaseValueAttribute,
        "PlayerControllerAttributeContextResolver", "PlayerClassAttributeValueResolver")
    init.ValueFormula.Level.BaseValueAttribute = attribute(
        "WilhelmDropWeight", formula.Level.BaseValueAttribute,
        "NoContextNeededAttributeContextResolver", "ClassDropWeightValueResolver")
    return init


def _is_class_weight(init) -> bool:
    try:
        chain = init.ValueFormula.Multiplier.BaseValueAttribute.ValueResolverChain
        return len(chain) > 0 and chain[0].Class.Name == "PlayerClassAttributeValueResolver"
    except Exception:  # noqa: BLE001
        return False


def _ensure_class_list_entry(label: str, list_path: str, leaf: str, weight_name: str) -> str:
    pool = _find("ItemPoolDefinition", list_path)
    ours = _find("ItemPoolDefinition", f"{POOL_GROUP}.{leaf}")
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if pool is None or ours is None or class_id is None:
        return ""                       # that DLC not installed, or not built yet
    items = pool.BalancedItems
    if not len(items):
        return ""                       # not filled yet: whatever fills it is not pre-empted
    ours_path = ours._path_name()
    mine, template = None, None
    for b in items:
        entry_pool = b.ItmPoolDefinition
        if entry_pool is not None and entry_pool._path_name() == ours_path:
            mine = b
        elif template is None and entry_pool is not None:
            template = b
    if template is None:
        return f"{label}: no stock entry to copy the weight from"
    ref = template.Probability
    class_shaped = _is_class_weight(ref.InitializationDefinition)
    weight = _class_weight(class_id, ref.InitializationDefinition, weight_name) if class_shaped else ref.InitializationDefinition
    if mine is not None:
        cur = mine.Probability.InitializationDefinition
        if (cur._path_name() if cur is not None else None) == (weight._path_name() if weight is not None else None) \
                and float(mine.Probability.BaseValueConstant) == float(ref.BaseValueConstant):
            return ""
        mine.Probability.InitializationDefinition = weight
        mine.Probability.BaseValueConstant = float(ref.BaseValueConstant)
        mine.Probability.BaseValueScaleConstant = float(ref.BaseValueScaleConstant)
        how = "re-weighted"
    else:
        prob = unrealsdk.make_struct("AttributeInitializationData", BaseValueConstant=float(ref.BaseValueConstant),
                                     BaseValueAttribute=None if class_shaped else ref.BaseValueAttribute,
                                     InitializationDefinition=weight, BaseValueScaleConstant=float(ref.BaseValueScaleConstant))
        items.emplace_struct(ItmPoolDefinition=ours, InvBalanceDefinition=None, Probability=prob,
                             bDropOnDeath=bool(template.bDropOnDeath))
        how = f"added as entry {len(items)}"
    note = (f"{label}: {ours.Name} {how} of {pool.Name} ({'class check' if class_shaped else 'plain weight'}, "
            f"template {template.ItmPoolDefinition.Name})")
    unrealsdk.logging.info(f"{TAG} class mods: {note}")
    return note


def _ensure_class_lists() -> str:
    return "; ".join(n for n in (_ensure_class_list_entry(*row) for row in CLASS_LISTS) if n)


def _class_lists_missing() -> bool:
    for _label, list_path, leaf, _weight in CLASS_LISTS:
        pool = _find("ItemPoolDefinition", list_path)
        if pool is None:
            continue
        items = pool.BalancedItems
        n = len(items)
        if not n:
            continue
        last = items[n - 1].ItmPoolDefinition
        if last is not None and last.Name == leaf:
            continue
        if not any(b.ItmPoolDefinition is not None and b.ItmPoolDefinition.Name == leaf for b in items):
            return True
    return False


ROLL_CHECK_SECONDS = 1.0


def _repair_before_roll(reason: str) -> None:
    """The lists are rebuilt at every character load and enemies roll their drops when they spawn, so a check from the
    tick came too late for a map's first tubbies (the Jack mod, 2026-09-26): checked at the roll itself. Every roll
    and loot spawn ran is_wilhelm, two find_objects and a walk of the lists (2026-10-11 audit): an "ok" answer now holds
    for ROLL_CHECK_SECONDS, and a level start clears it (the lists are rebuilt then)."""
    if not _state["done"]:
        return
    now = time.monotonic()
    if now < _state.get("lists_ok_until", 0.0):
        return
    try:
        if not character.is_wilhelm(get_pc()) or not _class_lists_missing():
            _state["lists_ok_until"] = now + ROLL_CHECK_SECONDS
            return
        _ensure_class_lists()
        _state["roll_repairs"] += 1
        if _state["roll_repairs"] <= 8:
            unrealsdk.logging.info(f"{TAG} class mods: lists repaired before a {reason}")
    except Exception:  # noqa: BLE001
        _log_once("roll-repair", f"repair before a {reason} failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.ItemPool:SpawnBalancedInventoryFromPool", Type.PRE)
def _before_pool_roll(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _repair_before_roll("pool roll")


@hook("WillowGame.Behavior_SpawnLoot:ApplyBehaviorToContext", Type.PRE)
def _before_loot_spawn(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _repair_before_roll("loot spawn")


# --- the Chronicler as Digistruct Peak's reward (the Jack mod's mechanism) --------------------------------------------
def _chronicler_reward(mission, pc, why: str, ours=None) -> None:
    """His pool on "More History of Simulated Violence"'s reward list for Wilhelm, off it for anyone else: only ours is
    touched, so the Jack mod's Chronicler (same mission, same mechanism) coexists."""
    try:
        if mission.Name != "M_TestingZoneRepeatable" or mission._path_name() != CHRONICLER_MISSION:
            return
    except Exception:  # noqa: BLE001
        return
    try:
        pool = _find("ItemPoolDefinition", f"{POOL_GROUP}.{CHRONICLER_POOL}")
        if ours is None:
            ours = pc is not None and character.is_wilhelm(pc)
        want = pool is not None and ours
        r = mission.Reward
        cur = [x for x in r.RewardItemPools if x is not None]
        new = [x for x in cur if x.Name != CHRONICLER_POOL] + ([pool] if want else [])
        if [x._path_name() for x in new] != [x._path_name() for x in cur]:
            r.RewardItemPools = new
            mission.Reward = r
        key = f"chron:{why}:{want}"
        if key not in _state["logged"]:
            _state["logged"].add(key)
            unrealsdk.logging.info(f"{TAG} class mods: More History of Simulated Violence ({why}): {CHRONICLER_NAME} "
                                   f"{'in the rewards (Wilhelm)' if want else 'not in the rewards'}")
    except Exception:  # noqa: BLE001
        _log_once("chron-fail", "Chronicler reward failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.MissionDefinition:GetItemRewardsForPlayer", Type.PRE, hook_identifier="wilhelm_chron_rewards")
def _before_player_rewards(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _state["in_rewards"] += 1
    _chronicler_reward(obj, args.WillowPC, "rewards")


@hook("WillowGame.MissionDefinition:GetItemRewardsForPlayer", Type.POST, hook_identifier="wilhelm_chron_rewards_post")
def _after_player_rewards(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _state["in_rewards"] = max(0, _state["in_rewards"] - 1)


@hook("WillowGame.MissionDefinition:GetItemRewardPools", Type.PRE, hook_identifier="wilhelm_chron_pools")
def _before_reward_pools(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The reward list on its own (the mission screens): the local player decides, unless a player's rewards are being
    worked out right now."""
    if _state["in_rewards"]:
        return
    _chronicler_reward(obj, get_pc(), "reward list")


def reward_sync_tick(ours: bool) -> None:
    """Every 3 s: the mission screens read the shared reward list directly, so it follows the local character between
    turn-ins (the Jack mod: the offer screens showed whatever the last turn-in left, 2026-09-27)."""
    now = time.monotonic()
    if now < _state["reward_at"]:
        return
    _state["reward_at"] = now + 3.0
    mission = _find("MissionDefinition", CHRONICLER_MISSION)
    if mission is not None:
        _chronicler_reward(mission, None, "local character", ours)


# --- the Legendary Enforcer's "while Wolf and Saint are active" -------------------------------------------------------
# TPS's Skill_LegendaryEnforcer (+10% movement speed) waits on GD_Enforcer_Skills.Misc.Flag_AirpowerActive, which TPS's
# PersonalAssistActionSkill sets (TPS-only); his action skill is Gaige's Deathtrap, so the flag is set from here.
FLAG = "GD_Enforcer_Skills.Misc.Flag_AirpowerActive"


def _flag_tick(pc) -> None:
    from . import hunterkiller
    out = hunterkiller._wolf(pc) is not None
    if _state["flag"] == out:
        return
    flag = _find("FlagDefinition", FLAG)
    if flag is None:
        return
    try:
        flag.SetValue(ContextSource=pc, Value=out)
        _state["flag"] = out
    except Exception:  # noqa: BLE001
        _log_once("flag-fail", "Flag_AirpowerActive: " + traceback.format_exc().splitlines()[-1])


# --- the pickup mesh -------------------------------------------------------------------------------------------------
# The Jack mod's pocket watch stood on its edge on a pickup and was turned on the pickup's mesh clone only (RotOrigin broke
# the inventory icon's framing). The power core is modelled the same way, on its edge (bounds 3.4 x 15.3 x 13.3, thin on
# X; the watch 1.5 x 5 x 5.5), and stood up in chests (user 2026-10-11): the watch's pitch 90 left it on its side; (-90, -90, 0) is the look the user picked with `enforcer com rot`.
# `enforcer com rot p y r` tries others live.
PICKUP_ROTATION_DEG = (-90.0, -90.0, 0.0)
PICKUP_MESH_NAME = "Skel_Wilhelm_Powercore"


def _deg(deg: float) -> int:
    return int(round(deg * 65536.0 / 360.0)) & 0xFFFF


@hook("WillowGame.WillowItem:AttachMeshToPickup", Type.POST)
def _on_attach_mesh_to_pickup(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    if PICKUP_ROTATION_DEG is None:
        return
    try:
        if obj.Class.Name != "WillowClassMod":
            return
        d = obj.DefinitionData.ItemDefinition
        if d is None or not d._path_name().startswith(DEF_GROUP + "."):
            return
        _state["want_materials"] = True      # one of his on the ground: its look, whoever plays (next tick)
        try:
            comp = args.NewMesh
        except Exception:  # noqa: BLE001
            comp = None
        if comp is None:
            # chest items came with no NewMesh and stayed standing (user 2026-10-11): the Jack mod's fallback, the
            # pickup's own SkeletalMeshComponent carrying the power core
            for c in args.Pickup.AllComponents:
                try:
                    if c.Class.Name == "SkeletalMeshComponent" and c.SkeletalMesh is not None \
                            and c.SkeletalMesh.Name == PICKUP_MESH_NAME:
                        comp = c
                        break
                except Exception:  # noqa: BLE001
                    continue
        if comp is None:
            _log_once("pickup-nomesh", "pickup mesh not found on attach: power core left standing")
            return
        p, y, r = PICKUP_ROTATION_DEG
        comp.SetRotation(NewRotation=unrealsdk.make_struct("Rotator", Pitch=_deg(p), Yaw=_deg(y), Roll=_deg(r)))
        _log_once("pickup-rotated", f"pickup mesh {comp.Name} of {d.Name} rotated {PICKUP_ROTATION_DEG}")
    except Exception:  # noqa: BLE001
        _log_once("pickup-rot", "pickup rotation failed: " + traceback.format_exc().splitlines()[-1])


def _holds_ours(pc) -> bool:
    """One of his class mods in this player's backpack or equipped (a trade, a drop picked up as another class)."""
    try:
        inv = pc.GetPawnInventoryManager()
    except Exception:  # noqa: BLE001
        return False
    if inv is None:
        return False
    items = list(inv.Backpack)
    it = inv.ItemChain
    while it is not None and len(items) < 512:
        items.append(it)
        it = it.Inventory
    for it in items:
        try:
            if it is not None and it.Class.Name == "WillowClassMod":
                d = it.DefinitionData.ItemDefinition
                if d is not None and d._path_name().startswith(DEF_GROUP + "."):
                    return True
        except Exception:  # noqa: BLE001
            continue
    return False


# --- when -------------------------------------------------------------------------------------------------------------
def _setup_if_ready(why: str) -> None:
    from . import package
    if _state["done"] or not package.loaded():
        return
    try:
        _log(f"setup ({why}): " + setup())
    except Exception:  # noqa: BLE001
        _log(f"setup ({why}) failed: " + traceback.format_exc().splitlines()[-1])


def after_package_load(why: str) -> None:
    """package._load_and_register: his package is resident and rooted."""
    _setup_if_ready(f"package load, {why}")


@hook("WillowGame.WillowGameViewportClient:NotifyDlcRefreshComplete", Type.PRE, hook_identifier="wilhelm_com_dlc_refresh")
def _on_dlc_refresh_complete(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """The menu's DLC pass is over and the startup last-save load follows: a save holding one of his COMs decodes
    through the libraries, so they must exist by then (his package normally loaded at the first frame)."""
    _setup_if_ready("DLC refresh complete")


@hook("WillowGame.FrontendGFxMovie:LaunchSaveGame", Type.PRE, hook_identifier="wilhelm_com_launch")
def _before_launch(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    """Any save's launch (Quick Startup launches at FrontendGFxMovie:Start, before the DLC refresh): his package and the
    libraries first, then the card lists (the Jack mod's presentations_before_launch)."""
    try:
        from . import package
        if not package.loaded() and character.registered():
            from . import audio
            if audio.wants_defer():
                audio.install_now("class mods at a save's launch")     # his banks need his audio install first
            package._state.pop("deferred", None)                      # the main menu's deferred load, done here
            package._load_and_register("a save's launch")             # his package, customs, then setup()
        _setup_if_ready("save launch")
        unrealsdk.logging.info(f"{TAG} class mods at a save's launch: {presentations_before_launch()}")
    except Exception:  # noqa: BLE001
        _log("at a save's launch: " + traceback.format_exc().splitlines()[-1])


@hook("Engine.WorldInfo:NotifyMatchStarted", Type.PRE, hook_identifier="wilhelm_com_level_start")
def _on_level_start(obj: UObject, args: WrappedStruct, ret, func: BoundFunction) -> None:
    _state["full_at"] = 0.0           # a new map: the full checks on the next tick
    _state["lists_ok_until"] = 0.0    # and the rolls' list check at once


FULL_CHECK_SECONDS = 60.0
LIGHT_CHECK_SECONDS = 10.0


def tick(pc) -> None:
    """From body's 1 s tick, any character (his COMs can sit in anyone's backpack; the class id serves co-op hosts):
    set up once his package is in, then a light check every 10 s and the full one once per map and every minute."""
    wilhelm = character.is_wilhelm(pc)
    reward_sync_tick(wilhelm)
    if wilhelm and _state["done"]:
        ensure_materials("his tick")
        _flag_tick(pc)
    elif _state["done"] and not _state["materials"] and _state.get("want_materials"):
        # another character with one of his class mods on screen (a drop, his backpack): its look now, or it shows
        # TPS's material, which BL2 draws untextured ("class mods aren't getting textures", reports 2026-10-15/25).
        # Still never at the menu (the black Gaige cliff when built at the DLC refresh, the Jack mod 2026-09-24)
        ensure_materials("one of his class mods in another character's game")
    now = time.monotonic()
    if now < _state["next_try"]:
        return
    _state["next_try"] = now + (LIGHT_CHECK_SECONDS if _state["done"] else 3.0)
    if not _state["done"]:
        _setup_if_ready("tick")
        return
    if not _pools_bound():
        _log("re-bound: " + bind_class_id())
    if not libraries_joined():
        _log("re-registered: " + setup(force=True))
        return
    if not wilhelm and not _state["materials"] and not _state.get("want_materials") and _holds_ours(pc):
        _state["want_materials"] = True
    if now < _state["full_at"]:
        return
    _state["full_at"] = now + FULL_CHECK_SECONDS
    notes = [_sync_icons()]
    if _presentations_missing():
        notes.append("presentations were replaced by another mod; " + _presentations() + "; "
                     + _chronicler_presentations())
    if wilhelm:
        notes.append(_ensure_class_lists())
    notes.append(_laser_rule())
    note = "; ".join(n for n in notes if n)
    if note:
        _log(note)


HOOKS = [_before_pool_roll, _before_loot_spawn, _before_player_rewards, _after_player_rewards, _before_reward_pools,
         _on_attach_mesh_to_pickup, _on_dlc_refresh_complete, _before_launch, _on_level_start]


# --- console: enforcer com ... -----------------------------------------------------------------------------------------
GIVE_TIERS = {"common": "_01_Common", "uncommon": "_02_Uncommon", "rare": "_03_Rare", "veryrare": "_04_VeryRare",
              "purple": "_04_VeryRare", "legendary": "_05_Legendary", "legendaryenforcer": "_05_Legendary",
              "slayer": "_06_SlayerOfTerramorphous", "slayerofterramorphous": "_06_SlayerOfTerramorphous",
              "projector": "_09_Projector", "chronicler": "_10_Chronicler", "chroniclerofpandora": "_10_Chronicler",
              "legendaryfighter": "_07_Lobelia_Fighter", "legendaryblaster": "_07_Lobelia_Blaster",
              "legendarygolem": "_07_Lobelia_Golem", "artificer": "_08_Aster", "aster": "_08_Aster"}
GIVE_ALL = ("common", "uncommon", "rare", "veryrare", "legendary", "slayer", "projector", "chronicler",
            "legendaryfighter", "legendaryblaster", "legendarygolem", "artificer")


def _spawn(bal, level: int, pc) -> list:
    kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
    ret = kernel.SpawnBalancedInventoryFromInventoryBalanceDefinition(InvBalanceDefinition=bal, Quantity=1,
                                                                      GameStage=level, AwesomeLevel=0,
                                                                      ContextSource=pc.Pawn, SpawnedInventory=[])
    return list((ret[1] if isinstance(ret, tuple) else []) or [])


def _drop(pc, spawned) -> str:
    """Each item a couple of metres in front of the player (WillowItem.DropFrom, what a pawn's death drops use)."""
    pawn = pc.Pawn
    yaw = float(pawn.Rotation.Yaw) * math.pi / 32768.0
    fwd = (math.cos(yaw), math.sin(yaw))
    out = []
    for k, inv in enumerate(spawned):
        dd = inv.DefinitionData
        try:
            name = inv.GenerateHumanReadableName()
        except Exception:  # noqa: BLE001
            name = "?"
        out.append(f"{name!r} ({dd.ItemDefinition.Name if dd.ItemDefinition else None}, "
                   f"maker {dd.ManufacturerDefinition.Name if dd.ManufacturerDefinition else None}, "
                   f"prefix {dd.PrefixItemNamePartDefinition.Name if dd.PrefixItemNamePartDefinition else None})")
        loc = unrealsdk.make_struct("Vector", X=pawn.Location.X + fwd[0] * 150 + k * 30, Y=pawn.Location.Y + fwd[1] * 150,
                                    Z=pawn.Location.Z + 40)
        vel = unrealsdk.make_struct("Vector", X=fwd[0] * 60, Y=fwd[1] * 60, Z=120)
        inv.DropFrom(StartLocation=loc, StartVelocity=vel, bTorque=False,
                     Torque=unrealsdk.make_struct("Vector", X=0, Y=0, Z=0), bForceNoRBPhysics=False)
    return ", ".join(out) or "nothing spawned"


def give(pc, what: str, level: int) -> str:
    """A rarity / named slot spawns from its balance; one of the ten standard COMs (blaster, golem ...) spawns from the
    very rare balance with its definition list narrowed to that COM for the one spawn (the item still records the very
    rare balance, which the save can encode)."""
    what = what.lower()
    if what == "all":
        return " | ".join(give(pc, w, level) for w in GIVE_ALL)
    if what in ("tubby", "lobelia"):
        what = random.choice(("legendaryfighter", "legendaryblaster", "legendarygolem"))
    if what.startswith("pool:"):
        pool = _find("ItemPoolDefinition", f"{POOL_GROUP}.{what[5:]}") or _find("ItemPoolDefinition", what[5:])
        if pool is None:
            return f"pool {what[5:]} not resident"
        kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
        ret = kernel.SpawnBalancedInventoryFromPool(Definition=pool, GameStage=level, AwesomeLevel=0, ContextSource=pc.Pawn,
                                                    SpawnedInventory=[], OuterPoolChance=1.0,
                                                    GameStageVarianceFormula=None, bInventoryMayDropOnDeath=True)
        return f"{pool.Name}: " + _drop(pc, list((ret[1] if isinstance(ret, tuple) else []) or []))
    standard = {leaf.lower(): leaf for leaf in PACKAGE_COMS[:10]}
    if what in standard:
        bal, d = _bal("_04_VeryRare"), _def(standard[what])
        saved = list(bal.ClassModDefinitions)            # empty: it inherits the ten from BalDef_ClassMod_Enforcer
        try:
            bal.ClassModDefinitions = [d]
            spawned = _spawn(bal, level, pc)
        finally:
            bal.ClassModDefinitions = saved
        return f"{standard[what]}: " + _drop(pc, spawned)
    suffix = GIVE_TIERS.get(what)
    if suffix is None:
        return (f"unknown '{what}': {' | '.join(GIVE_ALL)} | tubby | all | pool:<leaf> | "
                + " | ".join(standard))
    bal = _bal(suffix)
    if bal is None:
        return f"BalDef_ClassMod_Enforcer{suffix} not built (enforcer com setup)"
    return f"{what}: " + _drop(pc, _spawn(bal, level, pc))


def status() -> str:
    lines = [f"set up {_state['done']}, libraries joined {libraries_joined()}, pools bound {_pools_bound()}, "
             f"materials {_state['materials']}, laser rule {_state['laser_mode']}"]
    lines.append("definitions missing: " + str([leaf for leaf in COM_ORDER if _def(leaf) is None]))
    lines.append("balances missing: " + str([s for s in BALANCE_ORDER if _bal(s) is None]))
    lines.append(f"name parts: {len(_prefix_parts())}")
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    if class_id is not None:
        lines.append("pools: " + ", ".join(f"{p}={getattr(class_id, p).Name if getattr(class_id, p) is not None else None}"
                                           for p in POOLS))
    return " | ".join(lines)


def slots_report(pc) -> list:
    """Every COM of his the player carries: its slots as the item holds them (WillowInventory.AttributeSlots)."""
    out = []
    for it in _live("WillowClassMod"):
        try:
            d = it.DefinitionData.ItemDefinition
            if d is None or not d._path_name().startswith(DEF_GROUP + ".") or it.Owner is None:
                continue
            out.append(f"{d.Name} ({it.Name}) balance {it.DefinitionData.BalanceDefinition.Name}")
            for sl in it.AttributeSlots:
                if str(sl.SlotName) == "None":
                    continue
                a, c = sl.AttributeToModify, sl.ConstraintAttribute
                out.append(f"   {str(sl.SlotName):26s} {a.Name if a else None!s:40s} con={c.Name if c else None} "
                           f"grade={sl.EffectGrade} value={sl.ComputedModifierValue:.4f} active={sl.bActivated} "
                           f"skill={sl.bRunEffectsAsSkill}")
        except Exception:  # noqa: BLE001
            out.append("   unreadable: " + traceback.format_exc().splitlines()[-1][:120])
    return out or ["no class mod of his on the player or in the backpack"]


def card_report() -> list:
    """The card lines of every COM of his in the world or the inventory (WillowItem.UIStatModifiers, worked out when the
    item was made)."""
    out = []
    for it in _live("WillowClassMod"):
        try:
            d = it.DefinitionData.ItemDefinition
            if d is None or not d._path_name().startswith(DEF_GROUP + "."):
                continue
            out.append(f"{d.Name} ({it.Name}):")
            for m in it.UIStatModifiers:
                ap = m.AttributePresentation
                out.append(f"   {ap.Name if ap else None} {getattr(ap, 'Description', '')!r} total {float(m.ModifierTotal):.3f}")
        except Exception:  # noqa: BLE001
            out.append("   unreadable: " + traceback.format_exc().splitlines()[-1][:120])
    return out or ["no class mod of his found"]


def pres_report(attrs: list) -> list:
    out = []
    want = {a.lower() for a in attrs}
    for leaf in ("ClassModOverridePresentationList", "DefaultPresentationList"):
        lst = _find("AttributePresentationListDefinition", f"{MAIN_LISTS}.{leaf}")
        if lst is None:
            out.append(f"{leaf}: missing")
            continue
        items = list(lst.Attributes)
        out.append(f"{leaf}: {len(items)} entries")
        for i, x in enumerate(items):
            try:
                a = x.Attribute.Name if x is not None and x.Attribute is not None else None
            except Exception:  # noqa: BLE001
                a = None
            if a is not None and str(a).lower() in want:
                out.append(f"  [{i}] {a}: {x._path_name()} {str(x.Description)!r} icon {str(x.Icon)!r}")
    return out


ROLL_ALIASES = {
    # the tubby ("chubby") drop: its heaviest entry is Pool_ClassMod_Lobelia_All, which Gearbox's hotfixes put there
    # (nothing in the files: without the hotfixes no tubby drops any class's Lobelia COM)
    "tubby": "GD_Itempools.Runnables.Pool_ChubbieUniques",
    "lobelia": LOBELIA_ALL, "aster": ASTER_LIST,
    "legendary": "GD_Itempools.ClassModPools.Pool_ClassMod_06_Legendary",
    "his": f"{POOL_GROUP}.Pool_ClassMod_Enforcer_07_Lobelia",            # his class id's LobeliaClassMods
    "rolls": f"{POOL_GROUP}.Pool_ClassMod_Enforcer_07_Lobelia_Rolls",      # its three balances
}


def _entry_name(b) -> str:
    x = b.ItmPoolDefinition or b.InvBalanceDefinition
    return x.Name if x is not None else "None"


def _weight(prob, ctx):
    """An entry's Probability evaluated as the kernel would, with this context (a player controller, a pawn, None)."""
    try:
        ev = unrealsdk.find_class("AttributeInitializationDefinition").ClassDefaultObject
        ret = ev.EvaluateInitializationData(InitializationData=prob, ContextSource=ctx)
        return float(ret[0] if isinstance(ret, tuple) else ret)
    except Exception:  # noqa: BLE001
        return None


def _w(prob, ctx) -> str:
    v = _weight(prob, ctx)
    return "err" if v is None else f"{v:g}"


def _gate(pool) -> str:
    try:
        g = pool.MinGameStageRequirement
        return g.Name if g is not None else "none"
    except Exception:  # noqa: BLE001
        return "?"


def _roll(pool, times: int, level: int, ctx, drop_one: bool, pc) -> tuple:
    """(tally by definition, rolls that gave nothing, dropped line). One roll with drop_one drops it; more only count."""
    kernel = unrealsdk.find_class("ItemPool").ClassDefaultObject
    tally, empty, dropped = {}, 0, ""
    for _ in range(times):
        ret = kernel.SpawnBalancedInventoryFromPool(Definition=pool, GameStage=level, AwesomeLevel=0, ContextSource=ctx,
                                                    SpawnedInventory=[], OuterPoolChance=1.0,
                                                    GameStageVarianceFormula=None, bInventoryMayDropOnDeath=True)
        spawned = list((ret[1] if isinstance(ret, tuple) else []) or [])
        if not spawned:
            empty += 1
        if drop_one and times == 1:
            dropped = _drop(pc, spawned)
            continue
        for inv in spawned:
            try:
                d = inv.DefinitionData.ItemDefinition or getattr(inv.DefinitionData, "WeaponTypeDefinition", None)
                key = d.Name if d is not None else inv.Class.Name
            except Exception:  # noqa: BLE001
                key = inv.Class.Name
            tally[key] = tally.get(key, 0) + 1
    return tally, empty, dropped


def _tally_line(pool, times, level, ctx_label, tally, empty) -> list:
    his = sum(v for k, v in tally.items() if "Enforcer" in k)
    coms = sum(v for k, v in tally.items() if k.startswith("ClassMod"))
    out = [f"{pool.Name}, {times} rolls at level {level}, context {ctx_label}: {empty} gave nothing; class mods {coms}, "
           f"his {his}"]
    out += [f"   {v:4d}  {k}" for k, v in sorted(tally.items(), key=lambda kv: -kv[1])[:12]]
    return out


def chain_report(pc) -> list:
    """`enforcer com chain`: each link from a tubby to his three COMs: the tubby pool's Lobelia entry, his entry in the
    Lobelia list and what it weighs for this player, his class id's pool, its gate, the roll pool and the balances."""
    out = []
    pawn = pc.Pawn if pc is not None else None
    try:
        klass = pc.PlayerClass
        cid = klass.CharacterNameId.CharacterClassId if klass is not None else None
        out.append(f"player class {klass.Name if klass else None}, class id {cid.Name if cid else None}, Wilhelm "
                   f"{character.is_wilhelm(pc)}, playthrough {pc.GetCurrentPlaythrough() + 1}, set up {_state['done']}")
    except Exception:  # noqa: BLE001
        out.append("player: " + traceback.format_exc().splitlines()[-1][:120])
    tubby = _find("ItemPoolDefinition", ROLL_ALIASES["tubby"])
    lob = _find("ItemPoolDefinition", LOBELIA_ALL)
    if tubby is None:
        out.append("1. Pool_ChubbieUniques: not resident")
    else:
        entry = next((b for b in tubby.BalancedItems if b.ItmPoolDefinition is not None
                      and b.ItmPoolDefinition.Name == "Pool_ClassMod_Lobelia_All"), None)
        total = sum(v for v in (_weight(b.Probability, None) for b in tubby.BalancedItems) if v is not None)
        out.append(f"1. {tubby.Name}: {len(tubby.BalancedItems)} entries, total weight {total:g}; Lobelia list "
                   + (f"IN, weight {_w(entry.Probability, None)}" if entry is not None
                      else "NOT in it (the tubby hotfixes are not applied: no class gets tubby COMs)"))
    if lob is None:
        out.append("2. Pool_ClassMod_Lobelia_All: not resident (Commander Lilith / UVHM pack 2 content not loaded)")
    else:
        items = list(lob.BalancedItems)
        out.append(f"2. {lob.Name}: {len(items)} entries, gate {_gate(lob)}"
                   + ("; EMPTY (the game fills it at character load)" if not items else ""))
        for b in items:
            try:
                init = b.Probability.InitializationDefinition
                out.append(f"   {_entry_name(b)}: weight controller {_w(b.Probability, pc)} / pawn "
                           f"{_w(b.Probability, pawn)} / none {_w(b.Probability, None)}; init "
                           f"{init._path_name() if init is not None else None}")
            except Exception:  # noqa: BLE001
                out.append(f"   {_entry_name(b)}: unreadable")
    class_id = _find("PlayerClassIdentifierDefinition", CLASS_ID_PATH)
    lp = class_id.LobeliaClassMods if class_id is not None else None
    out.append(f"3. {CLASS_ID_PATH}.LobeliaClassMods -> {lp._path_name() if lp is not None else None}")
    for key in ("his", "rolls"):
        pool = _find("ItemPoolDefinition", ROLL_ALIASES[key])
        if pool is None:
            out.append(f"   {ROLL_ALIASES[key]}: not built")
            continue
        out.append(f"   {pool.Name}: gate {_gate(pool)}, entries "
                   + ", ".join(f"{_entry_name(b)} ({_w(b.Probability, None)})" for b in pool.BalancedItems))
    for t in TUBBIES:
        bal = _bal(f"_07_Lobelia_{t[1]}")
        if bal is None:
            out.append(f"   balance _07_Lobelia_{t[1]}: not built")
            continue
        try:
            makers = [m.Manufacturer.Name if m.Manufacturer is not None else None for m in bal.Manufacturers]
            d = bal.InventoryDefinition
            out.append(f"   {bal.Name}: {d.Name if d else None}, makers {makers}, class "
                       f"{bal.PlayerClassId.Name if bal.PlayerClassId else None}, DLC set {bal.DlcItemSet}, "
                       f"definition class {d.RequiredPlayerClass.Name if d is not None and d.RequiredPlayerClass else None}")
        except Exception:  # noqa: BLE001
            out.append(f"   {bal.Name}: unreadable")
    return out


def roll_report(pc, pool_path: str, times: int, level: int, context: str = "both") -> list:
    """`enforcer com roll <pool> [times] [level] [pawn|none|both]`: his entries in the tubby / Tina lists are checked
    (and put back) first, as the real roll's hook does; then the pool is rolled through the ItemPool kernel. Context
    pawn: the class check counts only his class. none: what an enemy's own roll has (no player: the check counts as 1,
    leaving the drop weights, own class 0.5, every other 0.083; the Jack mod's measurement). One roll drops the item."""
    pool = _find("ItemPoolDefinition", ROLL_ALIASES.get(pool_path.lower(), pool_path)) or \
        _find("ItemPoolDefinition", f"{POOL_GROUP}.{pool_path}") or \
        _find("KeyedItemPoolDefinition", pool_path)
    if pool is None:
        return [f"{pool_path}: not resident"]
    out = []
    if _state["done"]:
        out.append("lists: " + (_ensure_class_lists() or "his entries in place (or a list still empty)"))
    else:
        out.append("class mods not set up yet (enforcer com setup)")
    contexts = {"pawn": [("pawn", pc.Pawn)], "none": [("none", None)],
                "both": [("pawn", pc.Pawn), ("none", None)]}.get(context, [("pawn", pc.Pawn)])
    for k, (label, ctx) in enumerate(contexts):
        tally, empty, dropped = _roll(pool, times, level, ctx, k == 0, pc)
        if times == 1 and k == 0:
            out.append(f"{pool.Name} (context {label}): {dropped}")
            continue
        out += _tally_line(pool, times, level, label, tally, empty)
    return out


def tubbycheck_report(pc, level: int) -> list:
    """`enforcer com tubbycheck [level]`: the chain (chain_report), then rolls down it: the tubby pool and the Lobelia
    list with both contexts, his pool with its UVHM gate and with the gate lifted for those rolls, and a stock class's
    pool, which has the same gate (the control: nothing from it here = the area is below the gate for every class,
    vanilla: tubby COMs need an area of game stage 62+, UVHM)."""
    out = chain_report(pc)
    if _state["done"]:
        out.append("lists: " + (_ensure_class_lists() or "his entries in place (or a list still empty)"))
    for label, ctx in (("pawn", pc.Pawn), ("none", None)):
        for key, n in (("tubby", 100), ("lobelia", 40)):
            pool = _find("ItemPoolDefinition", ROLL_ALIASES[key])
            if pool is not None:
                tally, empty, _ = _roll(pool, n, level, ctx, False, pc)
                out += _tally_line(pool, n, level, label, tally, empty)
    his = _find("ItemPoolDefinition", ROLL_ALIASES["his"])
    if his is not None:
        tally, empty, _ = _roll(his, 10, level, pc.Pawn, False, pc)
        out += _tally_line(his, 10, level, f"pawn, gate {_gate(his)}", tally, empty)
        saved = his.MinGameStageRequirement
        if saved is not None:
            try:
                his.MinGameStageRequirement = None
                tally, empty, _ = _roll(his, 10, level, pc.Pawn, False, pc)
                out += _tally_line(his, 10, level, "pawn, gate lifted for these rolls", tally, empty)
            finally:
                his.MinGameStageRequirement = saved
    lob = _find("ItemPoolDefinition", LOBELIA_ALL)
    stock = next((b.ItmPoolDefinition for b in (lob.BalancedItems if lob is not None else [])
                  if b.ItmPoolDefinition is not None and not b.ItmPoolDefinition.Name.startswith("Pool_ClassMod_Enforcer")),
                 None)
    if stock is not None:
        tally, empty, _ = _roll(stock, 10, level, pc.Pawn, False, pc)
        out += _tally_line(stock, 10, level, f"pawn, stock control, gate {_gate(stock)}", tally, empty)
    return out


def command(words: list) -> None:
    """`enforcer com ...` (body.py)."""
    global PICKUP_ROTATION_DEG
    say = lambda msg: unrealsdk.logging.info(f"{TAG} com: {msg}")     # noqa: E731
    pc = get_pc()
    what = words[0].lower() if words else "status"
    try:
        level = int(pc.PlayerReplicationInfo.ExpLevel)
    except Exception:  # noqa: BLE001
        level = 30
    try:
        if what == "status":
            say(status())
        elif what == "setup":
            say(setup(force=True))
            _state["materials_retry"] = 0.0
            say(ensure_materials("console") if character.is_wilhelm(pc) else "materials wait for Wilhelm")
        elif what == "give":
            say(give(pc, words[1] if len(words) > 1 else "veryrare", int(words[2]) if len(words) > 2 else level))
        elif what == "slots":
            for line in slots_report(pc):
                say(line)
        elif what == "card":
            for line in card_report():
                say(line)
        elif what == "pres":
            for line in pres_report(words[1:] or ["WeaponSpread", "AccuracyMaxValue", "LezerFighter"]):
                say(line)
        elif what == "roll" and len(words) > 1:
            times = int(words[2]) if len(words) > 2 else 1
            for line in roll_report(pc, words[1], times, int(words[3]) if len(words) > 3 else level,
                                    words[4].lower() if len(words) > 4 else "both"):
                say(line)
        elif what == "chain":
            for line in chain_report(pc):
                say(line)
        elif what == "tubbycheck":
            for line in tubbycheck_report(pc, int(words[1]) if len(words) > 1 else level):
                say(line)
        elif what == "rot" and len(words) > 3:
            PICKUP_ROTATION_DEG = tuple(float(x) for x in words[1:4])
            # also the power cores already lying around (an open chest), so angles can be tried in place
            p, y, r = PICKUP_ROTATION_DEG
            n = 0
            for c in unrealsdk.find_all("SkeletalMeshComponent", exact=True):
                try:
                    if c.SkeletalMesh is not None and c.SkeletalMesh.Name == PICKUP_MESH_NAME \
                            and c.Owner is not None and c.Owner.Class.Name == "WillowPickup":
                        c.SetRotation(NewRotation=unrealsdk.make_struct("Rotator", Pitch=_deg(p), Yaw=_deg(y),
                                                                        Roll=_deg(r)))
                        n += 1
                except Exception:  # noqa: BLE001
                    continue
            say(f"pickup rotation {PICKUP_ROTATION_DEG} (degrees, pitch yaw roll): {n} lying pickups turned, "
                "and every new one")
        else:
            say("enforcer com status | setup | give <name|rarity|all|tubby|pool:<leaf>> [level] | slots | card | "
                "pres [attr ...] | roll <pool|tubby|lobelia|aster|his|rolls> [times] [level] [pawn|none|both] | "
                "chain | tubbycheck [level] | rot <pitch> <yaw> <roll>")
    except Exception:  # noqa: BLE001
        unrealsdk.logging.error(f"{TAG} com failed:\n{traceback.format_exc()}")
