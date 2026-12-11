# D3 Ultimate Eternal Asset Studio 1.0

The first full release: browse everything your own copy of Diablo III: Eternal Collection 2.7.7
is made of, make new monsters, items, looks, animation, sound, effects, skills and places in
Blender with step-by-step wizards, try each in the game with one button, and share what you made
as a recipe that others build from their own copy.

**No part of the game is in this release.** The studio reads the copy you own (PS4 or Switch),
and everything it builds stays on your computer. Recipes hold only your own work and the names
of the game's files you picked.

## What is in it

- **The library**: every file of a PS4 or Switch copy indexed, searched, and exported to JSON
  (through the game's own type tables), PNG, WAV and glTF, with a "used by" graph. Every file
  reads and writes back byte for byte.
- **D3 Studio**, a Blender add-on (Blender 5.3.1): the library browser with thumbnails, every
  shelf's wizard, Stage, Test in game, and recipes.
- **Wizards**
  - **Monster**: your mesh, rig and clips from Blender, its own stats, drops, zone and an
    attack of its own (Power, AI, effect and sound).
  - **Look**: a stock actor with your pictures or a reshaped body.
  - **Item**: name in every language, icon, affixes, rarity, and where it drops (a cheat, a
    treasure class, or your monster).
  - **Animation**: a stock clip edited in Blender, written back on its rig with its events.
  - **Sound**: your sound file as a new bank, played by a clip.
  - **Effect**: particles in your colours and texture, with a light, previewed in Blender.
  - **Skill**: a new player skill for one class, with its rune, in the game's skill menu.
  - **Place** (new): a zone of the game's tiles laid out in Blender with the start, waypoint,
    boss and ways out, the game's monsters with yours among them, a name and a pin on an act's
    map, and props you modelled. Heroes and monsters walk around your props: the studio cuts
    the tile's walkable ground under each one.
- **Recipes** (new): `studio.py recipe pack|check|show|build`, and **Export recipe** and
  **Import recipe** in the add-on. One small text-only file per bundle (a Place packs the
  Item, Monster and Effect it uses). Each recipe passes the repository's leak guard and a
  private-detail check before it is written, and is checked again before it is built. A recipe
  made on PS4 data builds on a Switch copy and the other way round.

## Tested

Each wizard was run through the add-on on PS4 and Switch data and checked in game. For 1.0, a
Place with a wizard-made monster (with a wizard-made effect on its attack) that drops a
wizard-made item, and two props, was made on PS4 data, packed as a recipe, then built from the
recipe alone on a fresh clone with a fresh Blender profile, new work folders and a Switch copy,
and played: the monsters spawn in the zone, drop the item, the props stand where they were put
with the ground cut under them, and the way out leads to town. The same bundle made on Switch
data built and played on PS4 data.

## Known limits

- A **walkable floor of your own** (a new tile from a Blender mesh) is not in 1.0. Props stand
  on the game's tiles.
- Props cannot stand on the few outdoor edge tiles whose pathing data the studio cannot rebuild
  (the wizard says which).
- A recipe cannot carry a stock mesh you reshaped, a stock clip you edited or a stock texture
  you painted over; share the project file and repeat the edit on the other copy.
- The way out of a Place shows a "!!Missing!!" label when you point at it (NSD3Recomp's zone
  doors; going through it works).
- Not in 1.0: new shader code, online play with custom assets, new hero classes.

## Needs

Your own Diablo III: Eternal Collection 2.7.7 (PS4 or Switch), an NSD3Recomp build with the
Cheats and Loose Files mods, Python 3.10+ with NumPy, and Blender 5.3.1. Start with
[TRYING-THE-WIZARDS.md](TRYING-THE-WIZARDS.md).
