"""
Compare the property set of one or more classes between two decompressed script packages
(e.g. BL2 WillowGame.upk vs TPS WillowGame.upk), by outer index; the way the homing
parity and Action_AttackLoop state differences were established (2026-09-13).

    python upk_class_props.py <a.upk> <b.upk> <ClassName> [<ClassName> ...]
"""
import os, sys, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from upk_dump_props import Pkg
pkg = Pkg(sys.argv[1])
names = set(pkg.names)
print("names present:", {n: (n in names) for n in ["HomingRotationRate", "bAdjustHomingZVelocity", "bHomingCollisionAvoidance", "SearchRadius", "TargetSearchRange", "TargetSearchFOVAngle", "bBestForwardTarget", "HomingActor", "OzDoppelgangingActionSkill", "bAlwaysOrientInDirectionOfMovement"]})
for cls in sys.argv[2:]:
    cidx = None
    for j, (c, sup, outer, name, size, off) in enumerate(pkg.exports):
        if pkg.names[name[0]] if isinstance(name, tuple) else False:
            pass
    # find the class export by path
    try:
        cidx = pkg.find(cls)
    except SystemExit:
        print("class not found:", cls); continue
    kids = []
    for j, e in enumerate(pkg.exports):
        if e[2] == cidx:
            kids.append((pkg.class_of(j + 1).split(".")[-1], pkg.obj_path(j + 1).split(".")[-1]))
    props = [(c, n) for c, n in kids if c.endswith("Property")]
    print(f"== {cls}: {len(kids)} children, {len(props)} properties")
    print("   " + " ".join(f"{c[:-8]}:{n}" for c, n in props))
