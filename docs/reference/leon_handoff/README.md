# Leon's Wilhelm handoff (reference)

Reverse-engineering reports from Leon (athena dev)'s own Wilhelm port (`Wilhelm_handoff_20261006.zip`, handed to this
project 2026-10-06). Read from TPS's cooked data, UnrealScript bytecode and `BorderlandsPreSequel.exe`; not measured
in game unless a report says so. Copied unchanged:

- `tps_re_saint.md`  Saint's native movement (OzSupportDrone physCustom), heal skill, HUD
- `tps_re_wolf.md`   Wolf's AI tree, flight mode, patrol around the player, swoop, glows
- `tps_re_events.md` the action skill's natives: duration, input, recall / refund, Saint creation
- `tps_re_skills.md` every drone skill: TPS mechanism, what BL2 runs natively

The zip's `research/06_aurelia.md` (a third-party Aurelia port) is not used by this project.
