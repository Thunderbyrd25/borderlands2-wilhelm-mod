"""
Wilhelm (Borderlands: The Pre-Sequel's Enforcer) as a Borderlands 2 character, built on Gaige.

character.py: Wilhelm on the character select (a DLC character, package id 28, his class a copy of Gaige's on his own
pawn). package.py: GD_Wilhelm_SF (his pawn, body, animations, default head and skin) loaded by path from DLC/Wilhelm.
customs.py: his heads and skins as customizations of his own. body.py: the switch guard and the `wilhelm` command.
menucam.py: the Quick Change / inventory cameras raised for his height (TPS's Customization_Definition_Wilhelm).
Plays with Gaige's skills and Deathtrap until his are ported (docs/wilhelm-port.md).
"""
import unrealsdk
from mods_base import build_mod

from . import audio, body, character, customs, cybercommando, elements, hud, hunterkiller, melee, menucam, package, progression, reactions, saint, throw, voice, wolf

__version__ = "0.1.0"

# at import: the menu checks the last save before any hook of ours fires, and a Wilhelm save needs his PackageDef
# (id 28) and roster entry by then
character.safe_register("import")

_mod = build_mod(
    name="Wilhelm",
    description="Wilhelm, the Pre-Sequel's Enforcer, as a Borderlands 2 character built on Gaige (in development: "
                "his look is in, he plays with Gaige's skills for now).",
    hooks=character.HOOKS + package.HOOKS + customs.HOOKS + body.HOOKS + wolf.HOOKS + audio.HOOKS + saint.HOOKS + menucam.HOOKS + hud.HOOKS + voice.HOOKS + throw.HOOKS + reactions.HOOKS + melee.HOOKS + hunterkiller.HOOKS + progression.HOOKS + cybercommando.HOOKS + elements.HOOKS,
    options=[*progression.make_options(), customs.make_option()],
)
progression.settings_ready()      # after build_mod has loaded the saved values (their callbacks must not refund)
unrealsdk.logging.info(f"{character.TAG} Wilhelm {__version__} loaded")
