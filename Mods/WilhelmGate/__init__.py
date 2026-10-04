"""
Wilhelm, gate 1 (dev): his own Pre-Sequel pawn (tools/wilhelm_gate.py builds it) running in Borderlands 2.

    wilgate on       load the gate package (DLC/Wilhelm/Compat/Content/GD_WilhelmGate_SF.upk) and keep it
                     resident; from the next pawn spawn on you are Wilhelm: Save & Quit, then Continue
    wilgate off      your class's own pawn from the next spawn (Save & Quit, Continue)
    wilgate fist | legs | cannon [0|1]
                     flip a cyborg-augmentation switch on your pawn (Power Fist arm, Shock Absorbers legs,
                     Vengeance Cannon on the shoulder); without a value it toggles
    wilgate view     third person on / off
    wilgate status   the package, the archetype, what BL2's pawn data manager finds by that path, your pawn
    wilgate parts    every component of your pawn: mesh or template, hidden, material overrides
    wilgate probe    read-only: the body composition BL2's native switch code uses, every live instance-data
                     entry, what each part draws; and whether flipping a switch is safe (the switch commands
                     refuse when it is not: the first `wilgate fist` crashed in BL2's own code)
    wilgate mat own | gaige | noemissive | nomask
                     one material on all his parts, to find what makes them green (see the note at MAT_MODES)

Play a Gaige save: the gate package is a copy of her streaming package with Wilhelm copied in, and her own
package loads first when she is the character, so its copies of her objects stay unused.

How the spawn works (WillowGameInfo.SpawnDefaultPawnFor, read from BL2's script): the player's pawn is spawned
from the archetype that pc.PlayerClass.PawnArchetypePath names, looked up with the pawn data manager's
FindAlreadyLoadedObject. A PRE hook points that path at GD_Enforcer_Streaming.Pawn_Enforcer for the one call and
the POST hook puts it back, so nothing else (the menu stand-in, the save, co-op) ever sees it.

His body is a BodyComposition (56 attachments): the part meshes are components of his pawn archetype, chosen by
instance-data switches. The gate passes when his body, head and arms draw and animate and the three switches swap
his parts. BL2's customization system re-applies your character's head and skin to the pawn on its own schedule:
a watch (every 0.5 s, from the player's tick) puts his head back and clears skin overrides on his parts, and
logs each time it had to. Only object paths are kept between calls, never objects.
"""
import os
import time
import traceback

import unrealsdk
from mods_base import build_mod, get_pc, hook
from unrealsdk.commands import add_command
from unrealsdk.hooks import Block, Type

__version__ = "0.0.5"

TAG = "[WilhelmGate]"
GAME_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PACKAGE = os.path.join(GAME_ROOT, "DLC", "Wilhelm", "Compat", "Content", "GD_WilhelmGate_SF.upk")
ARCHETYPE = "GD_Enforcer_Streaming.Pawn_Enforcer"
BODY_CLASS = "GD_Enforcer_Streaming.BodyClass_Enforcer"
HEAD = "CD_Heads_Enforcer_MainGame.Skel_Enf000"
HEAD_MIC = "Char_Co_Enforcer.Material.Mati_Enforcer_Head"
BODY_MIC = "Char_Co_Enforcer.Material.Mati_Enforcer_Body"
OUR_MESHES = "Char_Co_Enforcer.Mesh."
SWITCHES = {"fist": "PowerFistActive", "legs": "ShockAbsorbersActive", "cannon": "VengeanceCannonTrained"}
RF_ROOTSET = 0x4000              # UE3 EObjectFlags; checked against the Transient package before use (Jack's rooting.py)
ROOTS = (("WillowPlayerPawn", ARCHETYPE), ("BodyClassDefinition", BODY_CLASS), ("SkeletalMesh", HEAD),
         ("MaterialInstanceConstant", HEAD_MIC), ("MaterialInstanceConstant", BODY_MIC))

_state = {"armed": False, "restore": None, "switches": {}, "next_check": 0.0, "heals": 0, "refresh_at": [],
          "dressed_pawn": None, "probe_at": None, "blocked": {}}


def _log(msg: str) -> None:
    unrealsdk.logging.info(f"{TAG} {msg}")


def _find(cls: str, path: str):
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _path(obj) -> str:
    return obj._path_name() if obj is not None else "None"


def _load() -> str:
    if _find("WillowPlayerPawn", ARCHETYPE) is not None:
        return "gate package already loaded"
    if not os.path.exists(PACKAGE):
        return f"{PACKAGE} missing: run tools/wilhelm_gate.py --install"
    try:
        unrealsdk.load_package(PACKAGE)
    except Exception as e:  # noqa: BLE001
        return f"load failed: {e}"
    if _find("WillowPlayerPawn", ARCHETYPE) is None:
        return f"{PACKAGE} loaded by path, but {ARCHETYPE} is not in memory"
    return "gate package loaded by path"


def _root() -> str:
    """RF_RootSet on the archetype, the body class and the head parts, so map loads and GC keep them (and
    everything they reference) resident for the session; never released (Jack's lesson: releasing let native
    tables keep pointers to purged objects)."""
    transient = _find("Package", "Transient")
    if transient is None or not int(transient.ObjectFlags) & RF_ROOTSET:
        return "RF_RootSet bit not confirmed on the Transient package: not rooting (a map load may purge the gate)"
    done = []
    for cls, path in ROOTS:
        obj = _find(cls, path)
        if obj is None:
            done.append(f"{path.rsplit('.', 1)[-1]} missing")
            continue
        obj.ObjectFlags = int(obj.ObjectFlags) | RF_ROOTSET
        done.append(path.rsplit(".", 1)[-1])
    return "rooted " + ", ".join(done)


def _pawn_data_lookup() -> str:
    """What the spawn's own lookup returns for the archetype path (native; callable from Python)."""
    try:
        globs = [g for g in unrealsdk.find_all("WillowGlobals") if not g.Name.startswith("Default__")]
        if not globs:
            return "no WillowGlobals instance"
        mgr = globs[0].GetPlayerPawnDataManager()
        found = mgr.FindAlreadyLoadedObject(ARCHETYPE)
        return f"FindAlreadyLoadedObject -> {_path(found)}"
    except Exception as e:  # noqa: BLE001
        return f"pawn data manager lookup failed: {e}"


def _is_wilhelm(pawn) -> bool:
    try:
        return pawn is not None and _path(pawn.ObjectArchetype) == ARCHETYPE
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------------ the spawn
# Two script functions read pc.PlayerClass.PawnArchetypePath and act on the pawn (BL2's script, 2026-10-03):
#   WillowGameInfo.SpawnDefaultPawnFor             spawns the pawn from that archetype
#   WillowPlayerController.ApplyCharacterClassDefaults  after the spawn: copies THAT archetype's BodyClass onto the
#                                                  pawn (FindAlreadyLoadedObject(PawnArchetypePath).BodyClass)
# The second run showed what happens when only the spawn sees Wilhelm's path: his pawn got Gaige's BodyClass,
# her body composition went on over his (her body mesh and skin on pawn.Mesh, his arm / shoulder / legs still
# attached), and every switch flip asserted (her 15 attachments against his indices up to 56). So both calls see
# his archetype path, and it goes back to the class's own afterwards: the menu stand-in, the save and the
# streaming-data load keep reading Gaige's.
def _swap_in(pc, label: str):
    cls = pc.PlayerClass if pc is not None else None
    if cls is None:
        return None
    if _find("WillowPlayerPawn", ARCHETYPE) is None:
        _log(f"{label}: the archetype is not resident (purged?); this call uses your class's own pawn. "
             "Run `wilgate on` again in game and Save & Quit.")
        return None
    old = cls.PawnArchetypePath
    if old == ARCHETYPE:
        return None
    cls.PawnArchetypePath = ARCHETYPE
    return (_path(cls), old)


def _swap_out(pc, restore) -> None:
    cls = pc.PlayerClass if pc is not None else None
    if cls is not None and _path(cls) == restore[0]:
        cls.PawnArchetypePath = restore[1]


@hook("WillowGame.WillowGameInfo:SpawnDefaultPawnFor", Type.PRE)
def _spawn_pre(obj, args, ret, func) -> None:
    if not _state["armed"]:
        return
    try:
        _state["restore"] = _swap_in(args.NewPlayer, "spawn")
        if _state["restore"] is not None:
            _log(f"spawn: {_state['restore'][0]} -> {ARCHETYPE} for this spawn (was {_state['restore'][1]})")
    except Exception:  # noqa: BLE001
        _log("spawn PRE failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowGameInfo:SpawnDefaultPawnFor", Type.POST)
def _spawn_post(obj, args, ret, func) -> None:
    restore = _state["restore"]
    if restore is None:
        return
    _state["restore"] = None
    try:
        _swap_out(args.NewPlayer, restore)
        # not possessed yet: the spawned pawn is the call's return value
        _log(f"spawn: path back to {restore[1]}; spawned {_path(ret)} from "
             f"{_path(ret.ObjectArchetype) if ret is not None else '-'}")
        now = time.monotonic()
        _state.update(next_check=now + 0.2, refresh_at=[now + 1.0, now + 2.5], heals=0, switches={},
                      probe_at=now + 3.0, blocked={})
    except Exception:  # noqa: BLE001
        _log("spawn POST failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPlayerController:ApplyCharacterClassDefaults", Type.PRE)
def _defaults_pre(obj, args, ret, func) -> None:
    if not _state["armed"]:
        return
    try:
        pawn = obj.Pawn
        try:
            pawn = args.P if args.P is not None else pawn
        except Exception:  # noqa: BLE001
            pass
        if pawn is not None and not _is_wilhelm(pawn):
            return
        _state["restore_defaults"] = _swap_in(obj, "class defaults")
        if _state["restore_defaults"] is not None:
            _log(f"class defaults: {ARCHETYPE} for this call (keeps his BodyClass on {_path(pawn)})")
    except Exception:  # noqa: BLE001
        _log("class defaults PRE failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPlayerController:ApplyCharacterClassDefaults", Type.POST)
def _defaults_post(obj, args, ret, func) -> None:
    restore = _state.get("restore_defaults")
    if restore is None:
        return
    _state["restore_defaults"] = None
    try:
        _swap_out(obj, restore)
        pawn = obj.Pawn
        _log(f"class defaults: path back to {restore[1]}; pawn BodyClass {_path(pawn.BodyClass) if pawn else '-'}")
    except Exception:  # noqa: BLE001
        _log("class defaults POST failed: " + traceback.format_exc().splitlines()[-1])


# ------------------------------------------------------------------ dressing: his head, no skin overrides
def _components(pawn) -> list:
    seen, out = set(), []
    for attr in ("Components", "AllComponents", "AttachedComponents"):
        try:
            comps = list(getattr(pawn, attr))
        except Exception:  # noqa: BLE001
            continue
        for c in comps:
            if c is None:
                continue
            key = c._path_name()
            if key not in seen:
                seen.add(key)
                out.append(c)
    for name in ("Mesh", "HeadMesh", "Arms"):
        try:
            c = getattr(pawn, name)
        except Exception:  # noqa: BLE001
            continue
        if c is not None and c._path_name() not in seen:
            seen.add(c._path_name())
            out.append(c)
    return out


def _set_mesh(comp, mesh) -> None:
    try:
        comp.SetSkeletalMesh(NewMesh=mesh)
    except TypeError:
        comp.SetSkeletalMesh(mesh)


def _dress(pawn) -> list:
    """His head on the head component; skin overrides cleared on every component drawing one of his meshes.
    Returns what had to change."""
    changed = []
    head = pawn.HeadMesh
    want = _find("SkeletalMesh", HEAD)
    if head is not None and want is not None:
        held = _path(head.SkeletalMesh)
        if held != HEAD:
            _set_mesh(head, want)
            changed.append(f"head was {held}")
        mats = [m for m in head.Materials if m is not None]
        if mats:
            for k in range(len(head.Materials)):
                head.SetMaterial(ElementIndex=k, Material=None)
            changed.append(f"head overrides {[m.Name for m in mats]}")
        if changed:
            try:
                pawn.DetachComponent(head)
                pawn.AttachComponent(head)
            except Exception as e:  # noqa: BLE001
                _log(f"head reattach failed: {e}")
    test = _state.get("test_mat")             # (class, path) of the `wilgate mat` material, or None = his own
    test_obj = _find(*test) if test else None
    for comp in _components(pawn):
        try:
            mesh = comp.SkeletalMesh
        except Exception:  # noqa: BLE001
            continue
        if mesh is None or not _path(mesh).startswith(OUR_MESHES):
            continue
        if test_obj is not None:
            cur = comp.Materials[0] if len(comp.Materials) else None
            if _path(cur) != test[1]:
                comp.SetMaterial(ElementIndex=0, Material=test_obj)
                changed.append(f"{comp.Name} ({mesh.Name}) -> test material {test_obj.Name}")
            continue
        mats = [m for m in comp.Materials if m is not None]
        if mats:
            for k in range(len(comp.Materials)):
                comp.SetMaterial(ElementIndex=k, Material=None)
            changed.append(f"{comp.Name} ({mesh.Name}) overrides {[m.Name for m in mats]}")
    return changed


# ------------------------------------------------------------------ the green parts (2026-10-03)
# His arm / shoulder / legs drew bright green in the world while drawing Char_Co_Enforcer.Material.Mati_Enforcer_Body
# (the probe), yet the same material showed his textures properly in the status menu. Master_Player's
# p_EmissiveColor defaults to (0.02, 9.05, 1.31) - that green - in both games; TPS's Master_Player is a different
# compile (material Id c852e8da... vs BL2's 2a86b6eb...), and his MIC carries Gaige's BL2 permutation tail. Each
# mode below puts one material on all of his parts so one session can tell the causes apart:
#   own         his MIC (the watch clears the customization system's instances)
#   gaige       Gaige's own BL2 body MIC (her texture on his UVs: wrong picture, but is it green?)
#   noemissive  a runtime child of his MIC with p_EmissiveColor black
#   nomask      a runtime child of his MIC with p_Masks = the master's black stub
MAT_MODES = ("own", "gaige", "noemissive", "nomask")
GAIGE_BODY_MIC = "Tulip_Char_Mechromancer.Materials.Mati_MechromancerBody"
BLACK_STUB = "Common_Textures.Stub.StubBlack_Gray"


def _set_test_material(mode: str) -> None:
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if not _is_wilhelm(pawn):
        _log("mat: your pawn is not Wilhelm's")
        return
    if mode == "own":
        _state["test_mat"] = None
    elif mode == "gaige":
        if _find("MaterialInstanceConstant", GAIGE_BODY_MIC) is None:
            _log(f"mat: {GAIGE_BODY_MIC} not in memory")
            return
        _state["test_mat"] = ("MaterialInstanceConstant", GAIGE_BODY_MIC)
    else:
        parent = _find("MaterialInstanceConstant", BODY_MIC)
        if parent is None:
            _log(f"mat: {BODY_MIC} not in memory")
            return
        _state["mic_serial"] = _state.get("mic_serial", 0) + 1
        # no template_obj: a copy of a cooked MIC inherits bHasStaticPermutationResource with nothing behind it
        # (the Jack mod's render-thread fault, 2026-09-25); a plain child uses its parent's resource
        mic = unrealsdk.construct_object("MaterialInstanceConstant", pawn, f"WilGate_{mode}_{_state['mic_serial']}")
        mic.SetParent(parent)
        if mode == "noemissive":
            mic.SetVectorParameterValue("p_EmissiveColor", unrealsdk.make_struct("LinearColor", R=0.0, G=0.0, B=0.0, A=1.0))
        else:
            tex = _find("Texture2D", BLACK_STUB)
            if tex is None:
                _log(f"mat: {BLACK_STUB} not in memory")
                return
            mic.SetTextureParameterValue("p_Masks", tex)
        _state["test_mat"] = ("MaterialInstanceConstant", mic._path_name())
    changed = _dress(pawn)
    _log(f"mat {mode}: " + ("; ".join(changed) if changed else "no part changed"))


def _dress_now(pawn, why: str) -> None:
    """Dress right after the game's own re-application: the status menu put Gaige's head back on entering, and the
    tick watch does not run while the menu is up (fourth run, 2026-10-03). Zane's gate dressed his menu body at the
    same POST."""
    if not _is_wilhelm(pawn):
        return
    try:
        changed = _dress(pawn)
        if changed:
            _state["heals"] += 1
            if _state["heals"] <= 40:
                _log(f"dressed after {why}: " + "; ".join(changed))
    except Exception:  # noqa: BLE001
        _log(f"dress after {why} failed: " + traceback.format_exc().splitlines()[-1])


@hook("WillowGame.WillowPlayerPawn:SetViewingThirdPersonMenu", Type.POST)
def _menu_dress(obj, args, ret, func) -> None:
    _dress_now(obj, "SetViewingThirdPersonMenu")


@hook("WillowGame.WillowPlayerPawn:CustomizationApplied", Type.POST)
def _custom_dress(obj, args, ret, func) -> None:
    _dress_now(obj, "CustomizationApplied")


@hook("WillowGame.WillowPlayerController:PlayerTick", Type.POST)
def _watch(obj, args, ret, func) -> None:
    now = time.monotonic()
    if now < _state["next_check"]:
        return
    _state["next_check"] = now + 0.5
    try:
        pawn = obj.Pawn
        if not _is_wilhelm(pawn):
            return
        if _state["refresh_at"] and now >= _state["refresh_at"][0]:
            _state["refresh_at"].pop(0)
            head = pawn.HeadMesh
            if head is not None:          # rebuilds what the head draws (Zane gate 3: a stale render proxy)
                head.SetHidden(True)
                head.SetHidden(False)
        changed = _dress(pawn)
        if changed:
            _state["heals"] += 1
            if _state["heals"] <= 20:
                _log("dressed: " + "; ".join(changed))
        if _state["probe_at"] is not None and now >= _state["probe_at"]:
            _state["probe_at"] = None          # once per spawn, after the customization system has settled
            _probe()
    except Exception:  # noqa: BLE001
        _state["next_check"] = now + 5.0
        _log("watch failed: " + traceback.format_exc().splitlines()[-1])


# ------------------------------------------------------------------ the switch crash (2026-10-03)
# `wilgate fist` died in BL2's own code: "Assertion failed: i>=0 && (i<ArrayNum...) Array.h 605". Read off the
# crash dump (EBP chain + disassembly of Borderlands2.exe): WillowPawn's native ChangeInstanceDataSwitch
# (+0xd486a0) calls the body-composition switch helper (+0x8f83f0) with the pawn's InstanceDataState (pawn+0xbb8),
# its ReplicatedInstanceDataState (pawn+0xbc4) and the BodyComposition.Attachments of the object whose pointer sits
# at pawn+0x92c (+0x220 into it). The helper (+0x8ee2a0) builds one record per attachment of THAT object, then
# indexes the records by BodyCompositionIndex - 1 of every live instance-data entry: an entry whose index is past
# that object's attachment count is the assertion. The probe below says which object that is and which entries.
NATIVE_BODY_PTR = 0x92C               # pawn offset the native switch code reads the body composition owner from
NATIVE_ATTACHMENTS = 0x220            # BodyComposition.Attachments inside that object


def _u32(address: int) -> int:
    import ctypes
    return ctypes.c_uint32.from_address(address).value


def _native_body_source(pawn):
    """(property name at the offset, address, the object if it is a BodyClassDefinition, its attachment count)."""
    addr = _u32(pawn._get_address() + NATIVE_BODY_PTR)
    prop = "?"
    try:
        for p in pawn.Class._properties():
            if int(p.Offset_Internal) == NATIVE_BODY_PTR:
                prop = p.Name
                break
    except Exception as e:  # noqa: BLE001
        prop = f"? ({e})"
    # the object is read through Python (the property found above, else a BodyClassDefinition at that address),
    # never by dereferencing the raw pointer: a wrong guess there would be a native fault of our own
    obj = None
    try:
        cand = getattr(pawn, prop) if prop and not prop.startswith("?") else None
        if cand is not None and hasattr(cand, "_get_address") and cand._get_address() == addr:
            obj = cand
        if obj is None:
            for cand in unrealsdk.find_all("BodyClassDefinition", exact=False):
                if cand._get_address() == addr:
                    obj = cand
                    break
    except Exception:  # noqa: BLE001
        pass
    count = None
    if obj is not None:
        try:
            count = len(obj.BodyComposition.Attachments)
        except Exception:  # noqa: BLE001
            count = None
    return prop, addr, obj, count


def _entries(pawn) -> list:
    out = []
    for k, e in enumerate(pawn.InstanceDataState.Data):
        comp = None
        try:
            comp = e.ComponentData.Component
        except Exception:  # noqa: BLE001
            pass
        out.append((k, str(e.Name), int(e.Type), int(e.BodyCompositionIndex), comp.Name if comp is not None else ""))
    return out


def _switch_safe(pawn):
    """None when the native switch code would not assert; otherwise why it would."""
    prop, addr, obj, count = _native_body_source(pawn)
    if count is None:
        return f"cannot read the attachment count behind pawn+{NATIVE_BODY_PTR:#x} ({prop})"
    high = [e for e in _entries(pawn) if e[3] > count]
    if high:
        return (f"{len(high)} live entr(y/ies) have BodyCompositionIndex > {count} (the attachments of "
                f"{_path(obj) if obj is not None else hex(addr)} via {prop}): {high[:6]}")
    return None


def _probe() -> None:
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        _log("probe: no pawn")
        return
    prop, addr, obj, count = _native_body_source(pawn)
    _log(f"probe: pawn {pawn.Name} archetype {_path(pawn.ObjectArchetype)}; BodyClass {_path(pawn.BodyClass)}")
    _log(f"probe: native switch body source pawn+{NATIVE_BODY_PTR:#x} = property {prop}, {addr:#x} = "
         f"{_path(obj) if obj is not None else 'not a BodyClassDefinition in memory'}, {count} attachments")
    entries = _entries(pawn)
    top = max((e[3] for e in entries), default=0)
    _log(f"probe: InstanceDataState {len(entries)} entries, highest BodyCompositionIndex {top}")
    for e in entries:
        _log(f"probe:   [{e[0]}] {e[1]} type {e[2]} index {e[3]} {e[4]}" + ("   <-- past the source" if count is not None and e[3] > count else ""))
    try:
        rep = pawn.ReplicatedInstanceDataState
        _log(f"probe: replicated SwitchStateBitField {int(rep.SwitchStateBitField):#x} ActiveSwitchValues "
             f"{int(rep.ActiveSwitchValues):#x} RemovedParts {int(rep.RemovedBodyCompositionPartsBitField):#x}")
    except Exception as e:  # noqa: BLE001
        _log(f"probe: replicated state unreadable: {e}")
    for c in _components(pawn):
        try:
            mesh = c.SkeletalMesh
        except Exception:  # noqa: BLE001
            continue
        if mesh is None:
            continue
        try:
            drawn = _path(c.GetMaterial(0))
        except Exception as e:  # noqa: BLE001
            drawn = f"? ({e})"
        try:
            own = _path(mesh.Materials[0]) if len(mesh.Materials) else "None"
        except Exception:  # noqa: BLE001
            own = "?"
        _log(f"probe: part {c.Name} {mesh.Name}: overrides {[m.Name if m else None for m in c.Materials]}, "
             f"draws {drawn}, mesh material {own}, hidden {bool(c.HiddenGame)}")
    why = _switch_safe(pawn)
    _log("probe: switches " + ("SAFE to flip" if why is None else "would crash: " + why))


@hook("WillowGame.WillowPawn:ChangeInstanceDataSwitch", Type.PRE)
def _switch_gate(obj, args, ret, func):
    """Every switch flip on Wilhelm's pawn, whoever makes it: the second crash (2026-10-03) was the inventory, the
    status menu flipping ViewingStatusMenu through the same native code as `wilgate fist`. A flip the native code
    would assert on is blocked and logged; any other pawn, and any safe flip, goes through untouched."""
    if not _is_wilhelm(obj):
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


# ------------------------------------------------------------------ console
def _switch(word: str, value) -> None:
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if not _is_wilhelm(pawn):
        _log("your pawn is not Wilhelm's: `wilgate on`, then Save & Quit and Continue")
        return
    why = _switch_safe(pawn)
    if why is not None:
        _log(f"not flipping (BL2's native switch code would assert, the 2026-10-03 crash): {why}")
        return
    name = SWITCHES[word]
    new = (0 if _state["switches"].get(name, 0) else 1) if value is None else int(value)
    pawn.ChangeInstanceDataSwitch(Switch=name, NewValue=new)
    _state["switches"][name] = new
    _log(f"{name} -> {new}")


def _status() -> None:
    pc = get_pc()
    arche = _find("WillowPlayerPawn", ARCHETYPE)
    _log(f"armed {_state['armed']}; package {'resident' if arche is not None else 'not loaded'} ({PACKAGE}); "
         f"archetype flags {hex(int(arche.ObjectFlags)) if arche is not None else '-'}; {_pawn_data_lookup()}")
    if pc is None:
        return
    cls = pc.PlayerClass
    _log(f"class {_path(cls)} PawnArchetypePath {cls.PawnArchetypePath if cls is not None else None}")
    pawn = pc.Pawn
    if pawn is None:
        _log("no pawn")
        return
    _log(f"pawn {pawn.Name} archetype {_path(pawn.ObjectArchetype)} body class {_path(pawn.BodyClass)}; "
         f"switches set here {_state['switches']}; {_state['heals']} watch fix(es)")


def _parts() -> None:
    pc = get_pc()
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        _log("no pawn")
        return
    for c in _components(pawn):
        what = ""
        for attr in ("SkeletalMesh", "StaticMesh", "Template"):
            try:
                v = getattr(c, attr)
            except Exception:  # noqa: BLE001
                continue
            what = f"{attr} {_path(v)}"
            break
        try:
            mats = [m.Name if m is not None else None for m in c.Materials]
        except Exception:  # noqa: BLE001
            mats = "-"
        try:
            hidden = f"hidden {bool(c.HiddenGame)} owner-no-see {bool(c.bOwnerNoSee)}"
        except Exception:  # noqa: BLE001
            hidden = ""
        _log(f"part: {c.Class.Name} {c.Name}: {what} {hidden} overrides {mats}")


def _command(line: str, cmd_len: int) -> None:
    words = line[cmd_len:].split()
    what = words[0].lower() if words else "status"
    try:
        if what == "on":
            _log(_load())
            _log(_root())
            _log(_pawn_data_lookup())
            _state["armed"] = True
            _log("armed: Save & Quit, then Continue, and you spawn as Wilhelm (a Gaige save)")
        elif what == "off":
            _state["armed"] = False
            _log("disarmed: Save & Quit, then Continue, for your own pawn (the gate package stays resident)")
        elif what in SWITCHES:
            _switch(what, words[1] if len(words) > 1 else None)
        elif what == "view":
            pc = get_pc()
            pc.SetBehindView(not pc.bBehindView)
            _log(f"third person {bool(pc.bBehindView)}")
        elif what == "status":
            _status()
        elif what == "parts":
            _parts()
        elif what == "probe":
            _probe()
        elif what == "mat" and len(words) > 1 and words[1].lower() in MAT_MODES:
            _set_test_material(words[1].lower())
        else:
            _log("wilgate on | off | fist | legs | cannon [0|1] | view | status | parts | probe | "
                 "mat own|gaige|noemissive|nomask")
    except Exception:  # noqa: BLE001
        _log("failed: " + traceback.format_exc())


add_command("wilgate", _command)

_mod = build_mod(
    name="Wilhelm (gate)",
    description="Development gate for Wilhelm in Borderlands 2: his Pre-Sequel pawn spawned by BL2. "
                "Console: wilgate on | off | fist | legs | cannon | view | status | parts.",
    hooks=[_spawn_pre, _spawn_post, _defaults_pre, _defaults_post, _watch, _menu_dress, _custom_dress, _switch_gate],
)
