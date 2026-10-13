# Enforcer 0.9.1

Update: drop the new sdk_mods folder in over the old one and start the game. On the first launch the mod rebuilds Wilhelm's two sound bank files from your Pre-Sequel install (a few seconds, at the main menu).

## New

- **Vehicles:** Wilhelm now uses proper seat animations as a driver, gunner or passenger in the Runner, the Bandit Technical and the DLC vehicles, and on the Boom Boom cannon and bandit turrets. He used to sit in his on-foot animations, or take the bandit's on the turrets.
- **Menu cameras match the Pre-Sequel:** the fast travel, inventory and Quick Change screens now frame Wilhelm the way the Pre-Sequel does. He used to look too tall because the camera sat too low.

## Fixes

- **DLC dialogue:** NPC dialogue in DLC missions (for example How Marcus Saved Mercenary Day) could go silent, with the mission skipping ahead through its lines. Wilhelm's callouts could also stop until a restart. His sound files shared internal IDs with BL2's own audio and replaced some of it. His sound banks are now fully separate.
- **"Unloadable Save Data" on launch:** on some PCs the popup appeared at the main menu every time with a Wilhelm save as the last one played, even though he loaded fine afterwards. His sounds could also be missing that session. He is now set up before the menu loads your last save, whenever Gaige's DLC finishes loading.
- **No popup while an update installs:** if Wilhelm was your last character, the menu now shows your newest other character while his files are rebuilt after an update, then switches back to Wilhelm when he's ready, instead of showing "Unloadable Save Data".
- **Meteor Slam:** the explosive nova no longer damages Wilhelm.
- **Saint's heal beam:** removed a rapid flashing glow where the beam reaches you, which could be a problem for photosensitive players. The beam itself is unchanged and no longer flickers on and off at full health.
- **Saint in vehicles:** Saint no longer stays behind forever when the action skill ends while you're in a vehicle. He now also follows and heals you while you drive.
- **Turning the mod on in the MODS menu:** Wilhelm's sounds now work in that session without disturbing other DLCs. A previous approach could break other DLCs' dialogue until a restart.
- **NPC dialogue kept separate:** Wilhelm's and his drones' dialogue sets were linked to BL2's whole NPC dialogue set (Claptrap, mission givers, Sanctuary conversations), a leftover of the Pre-Sequel's data. They now hold only his and the drones' own lines.
- **Cyborg parts in first person:** after learning, unlearning or respeccing Power Fist or Shock Absorbers, his third-person arm or legs could float in view in first person. They now stay hidden from you in first person, as they are in the Pre-Sequel.
- **Rapid Reinforcement icon:** its kill-skill icon no longer shows twice on the HUD.
- **Cyborg upgrade line:** the line he says when you learn an augment now plays when you close the skill menu, and never pauses or blocks other dialogue.

## For troubleshooting

- `enforcer dlc` lists every DLC and whether its sound files are loaded.
- `enforcer parts` lists every body part on Wilhelm and whether you can see it in first person.
- `enforcer menucam probe` and `enforcer view probe` log the menu and first-person camera positions.
