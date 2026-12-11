# Trying the wizards

This walks through each of the studio's wizards once, from a fresh clone to seeing the result in
the game. It takes about an hour the first time, most of it indexing your copy and building the
game. Everything you make stays private: it goes into an overlay folder in your work folder that
only a test build reads. Nothing in your game copy or your saves changes.

You need your own copy of Diablo III: Eternal Collection 2.7.7 (PS4 or Switch). Nothing from the
game is in this repository; every file the wizards write is built from your copy.

Sections 2 to 5 came with phase 3 (looks, items, animation, sound), 6 to 8 with phase 4
(effects, monster attacks, skills), and 9 and 10 with phase 5 (places and recipes). Each is on
its own; 7 and 8 use the overlay that 6 makes, and 9 can use a Monster or Item overlay.

## 1. Set up once

1. Put this repository and [NSD3Recomp](https://github.com/loremipsum1077/NSD3Recomp) side by
   side, and build NSD3Recomp with its **Cheats** and **Loose Files** mods, for the data you have
   (its README: a Switch-data build, or a PS4-data build with its PS4 pack folder). Run it once
   with `D3_DUMP_TYPES=~/d3-types/types277.json` to write the type tables.
2. Install Python 3.10+ with NumPy, and Blender (tested with 5.3.1). FFmpeg is optional: the
   studio uses it only for command-line sound conversion (Blender converts sound itself).
3. Index your copy into a library folder **outside any Git checkout** (a few minutes the first
   time; thumbnails are made later, as you browse):

   ```sh
   cd studio
   python3 library.py index --copy /path/to/romfs --out ~/d3-library/switch --types ~/d3-types/types277.json
   python3 library.py refs ~/d3-library/switch
   ```

   For a PS4 copy, point `--copy` at the game folder and use another library folder.
4. Build and install the Blender add-on:

   ```sh
   python3 studio/build_blender_addon.py ~/d3_studio.zip
   ```

   In Blender: **Edit → Preferences → Add-ons → Install from Disk**, pick the zip, enable
   **D3 Studio**. In the add-on's settings choose this checkout, NSD3Recomp, your library, a
   **work folder** (new and empty, outside Git), the game build, and which data it reads (for
   PS4 data, also the PS4 pack folder).
5. Open the sidebar in the 3D view (**N**) and the **D3 Studio** tab. On **Library**, pick a
   shelf and search; a file's picture, details and "used by" show below the list.

Every wizard works the same way: **New** on its shelf, then one step at a time. **Check** looks
over the step you are on, **Next** checks it and moves on. Problems show in red with what to do.
The last step, **Review and stage**, has two buttons:

- **Stage files** writes the overlay into your work folder.
- **Test in game** stages, then starts the build on that overlay with a throwaway save and hero
  (your own saves are not touched) and sends the commands that show what you made.

**Save** keeps your answers in a small project file (your inputs and the IDs of the stock files
you picked, no game data). Each project takes a block of 16 new asset IDs; the wizard picks the
next free block in your work folder, so projects never overlap.

The same wizards run from the command line (`python3 studio/studio.py steps <shelf>` lists a
wizard's fields; `new`, `set`, `validate`, `stage` and `launch` do the rest); the examples below
show both.

## 2. Look: a reskinned sword

A **Look** is a stock actor with new pictures (and, optionally, a reshaped mesh), added to the
game as an actor of its own beside the stock one.

1. **Library**, shelf **Look**, search `Sword_norm_base_01`, select the actor and press
   **Export to Blender**. The sword comes in with its textures.
2. Paint a new picture over its diffuse map, or open any PNG in Blender's Image Editor. Sizes are
   powers of two from 4 to 2048 a side; the picture is laid on the stock map's UV layout.
3. **New** on the Look shelf. Step 1: stock actor `Sword_norm_base_01`, an asset name (say
   `EmberSword`). Step 2: map 1 is already the sword's diffuse map; pick your picture as
   **Map 1: new picture**. Step 3 (optional): an edited copy of the mesh, same vertices.
4. **Stage files**. A weapon or armour look shows in the game through an item: go on to the
   Item wizard and pick this overlay as the item's model. (A monster's look is different:
   **Test in game** spawns it beside the hero.)

```sh
python3 studio/studio.py new look ~/work/sword.d3studio.json --library ~/d3-library/switch \
  --set start_from=Sword_norm_base_01 --set asset_name=EmberSword --set map1_from=Sword_norm_base_01_diff --set map1=map1
python3 studio/studio.py stage ~/work/sword.d3studio.json --library ~/d3-library/switch --build switch \
  --body ~/work/sword-body --out ~/work/sword-overlay        # sword-body/map1.png is the picture
```

## 3. Item: a legendary with its own name and icon

An **Item** is a new row in the game's item table: a name in every language, type, rarity,
level, up to four affixes, an icon, a model, and where it drops.

1. **New** on the Item shelf. Step 1: start from a stock item (`Sword_1H_001`), its **Name**
   (`Ember Blade`), optional translations (`frFR=Lame de braise; deDE=Glutklinge`), an asset name.
2. Step 2: item type, **Legendary** or **Rolled** (the game picks magic or rare stats), level.
3. Step 3: up to four affixes from the game's affix table (search `Damage`, `CriticalChance`).
4. Step 4: model: the stock one, or **A Look project's** with that project's overlay folder (the
   one Stage wrote for your sword). **Own icon**: a 64 × 128 picture in Blender (optional; the
   stock model's icon otherwise).
5. Step 5: where it drops: **Only by cheat** (`item <name>`), **A treasure class** (added to a
   stock treasure class at the chance you give), or **A Monster project's monster** (its
   overlay folder: that monster then drops it).
6. **Test in game** gives the item to the hero. Open the inventory: the item shows with its
   name in legendary orange, your icon, and its affixes. Equip it to see the model in hand.

## 4. Animation: an edited clip on a stock rig

An **Animation** project takes a stock monster's clip, lets you change it in Blender, and writes
it back on the same rig, as a new clip in a copy of the monster.

1. **Library**, shelf **Animation**, search `Skeleton_A`, **Export to Blender**. Each of its clips
   comes in as an action (`Skeleton_idle_01`, `Skeleton_attack_01`, …).
2. Pick an action, change it (rotate bones, add keys). Keep the armature as it came in: the
   bones are matched by name, and every bone keeps its place in the rig.
3. **New** on the Animation shelf. Step 1: the stock actor and the clip your action replaces
   (the idle by default). Step 2: your **Blender action**, its frames a second, a speed, and the
   hit frame for attacks. Step 3: keep the stock clip's events (footsteps, swings) and add up to
   two sounds at frames you choose.
4. **Test in game** spawns the copy (an idle clip: standing still, so you can watch it).

## 5. Sound: a new sound played by a clip

A **Sound** project brings a sound file into the game as a sound bank of its own, and has a
clip play it.

1. Make or find a sound (WAV, FLAC, MP3 or Ogg; mono or stereo; short for an effect).
2. Make an Animation project for the clip that plays it, and stage it. A monster plays its
   clips' events in a fight; standing calm, its idle's events are not played. So for a sound
   you hear each time, use an attack clip (`Skeleton_AttackNew` for `Skeleton_A`; the
   Animation wizard needs no Blender action to copy a clip as it is).
3. **New** on the Sound shelf. Step 1: the sound file, a stock sound whose reach and priority
   it takes (`Monster_SkeletonAttack`), an asset name. Step 2: volume and pitch variation.
   Step 3: **Played by**: an Animation project's overlay folder and the frame to play it at.
4. **Test in game** spawns the Animation project's monster beside the hero; each time it
   attacks, your sound plays at that frame.

The sound is written as Ogg Vorbis, and plays on both the PS4-data and the Switch-data builds:
NSD3Recomp's sound host decodes Ogg Vorbis whatever the platform. The game's own PS4 banks are
ATRAC9; the studio does not write ATRAC9, which only a real PS4 would need.

## 6. Effect: a frost burst

An **Effect** project is a particle system (a stock one with your colours, size, life, rate and
texture) and an effect group that plays it on a hardpoint, with a light if you want one. Powers
play effect groups: the next two wizards take this project's overlay.

1. **New** on the Effect shelf. Step 1: a stock particle whose movement you like (the default,
   `ItemPassive_Mighty_1H_006_coldAura_sparkles`, is a burst of sparks with a grey texture), an
   asset name (`FrostBurst`).
2. Step 2: colours at birth and death (`a0e8ff`, `2050ff`), size, life. The colour **multiplies**
   the texture's own colours: a grey or white texture takes any colour, while a yellow one turns
   blue into green. **Texture**: the stock particle's, another stock texture, or your own picture.
3. Step 3: particles a second, the emitter's radius, and whether it keeps going (leave it off for
   a burst on a hit). Step 4: the hardpoint (`HP_pelvis`), a scale, and a light.
4. **Preview in Blender** (in the add-on) draws the particles in Blender over two seconds, coloured as the
   game does: play the timeline to see them.
5. **Test in game** plays the effect on the hero every few seconds (step 5 sets how often).

```sh
python3 studio/studio.py new effect ~/work/burst.d3studio.json --library ~/d3-library/switch \
  --set asset_name=FrostBurst --set colour_start=a0e8ff --set colour_end=2050ff --set loops=false
python3 studio/studio.py stage ~/work/burst.d3studio.json --library ~/d3-library/switch --build switch --out ~/work/burst-overlay
```

## 7. Monster attacks: a monster with its own Power

The Monster wizard's **Attacks** step gives the new monster a real Power file, copied from a
stock monster power, and changes the monster's AI so that it uses it where the stock monster
used its own attack. Nothing is triggered by a cheat: the game's own AI picks the attack.

1. Make a monster as in the README (**Making a monster**), up to step 5, **Attacks**.
2. **Start from power**: a stock monster power. A melee hit, a projectile or a ground slam
   (`SiegebreakerDemon_Stomp`, an area attack) all work; powers run by a script are refused
   because their numbers live in the script. The default is the stock monster's own attack.
3. **Damage ×**, **Range**, **Area radius** (for an area attack), **Cooldown**, and an optional
   **Projectile** actor for a ranged one.
4. **Contact effect**: nothing, a stock effect group, or **A project of mine** with the Effect
   project's overlay folder. **Contact sound**: the same, with a Sound project's overlay. Both
   play on the monster at its attack clip's contact frame.
5. On to **Where it lives**: the zone's ordinary monster groups give way to yours at the share
   you set. Stage, then **Test in game**: the hero starts in your zone. Walk into the monsters;
   when they attack, the effect and sound play on each hit, and the damage is yours.

The overlay holds the Power (`+10`), the copied AIBehavior and AIStates (`+11` to `+14`) and the
contact EffectGroup (`+15`); the Effect and Sound projects' files are included.

## 8. Skill: a new player skill

A **Skill** project is a new player skill for one class, made from one of that class's stock
skills: its own name and description, damage, cost, cooldown, animation, icon, contact effect
and sound, and one rune. It sits beside the stock skill in the skill menu.

1. **New** on the Skill shelf. Step 1: the **Class** (Wizard) and a stock skill of that class
   (`Wizard_MagicMissile`, the default). The new skill takes the stock skill's place in its
   category, after it; a category the console menu shows full (five skills) is refused, so pick a
   skill from another one. The **Name** (`Frost Bolt`) and other languages.
2. Step 2: the description and short description start as the stock skill's with its name
   changed to yours; **Unlocks at level**.
3. Step 3: **Damage ×** (the damage numbers the description shows are scaled), **Resource cost**,
   **Cooldown**, and **Animation like** another power's.
4. Step 4: **One rune first**: which rune (A to E), its name (`Glacial Shard`), its text, and the
   level it unlocks at. The other four keep the stock skill's names. What each rune *does* is
   the stock skill's script, which the studio does not change.
5. Step 5: **Own icon** (a square 64 × 64 or 128 × 128 picture in Blender), and the contact effect and sound as in
   the Attacks step (your Effect and Sound projects' overlays).
6. **Test in game** starts a hero of that class, with damage numbers on, and puts the skill on
   the primary button (A) with your rune. Open the skill menu (**+**, then **R** to **Skills**,
   **A** on the primary slot): the new skill shows beside the stock one with your name, icon and
   rune; pick it with **A** there too. Cast it on monsters to see the damage numbers, the effect
   and (with `D3_SOUND_STATS=1`) the sound in the log.

```sh
python3 studio/studio.py new skill ~/work/bolt.d3studio.json --library ~/d3-library/switch \
  --set hero_class=Wizard --set display_name="Frost Bolt" --set damage=1.5 --set rune_name="Glacial Shard" \
  --set effect_from=project --set effect_overlay=$HOME/work/burst-overlay
python3 studio/studio.py stage ~/work/bolt.d3studio.json --library ~/d3-library/switch --build switch --out ~/work/bolt-overlay
python3 studio/studio.py launch ~/work/bolt-overlay --game /path/to/build/d3
```


## 9. Place: a zone of your own

A Place is a zone made of the game's own tiles: your layout of them, where heroes arrive, a
waypoint, a boss and ways out, which monsters live there (the game's, and up to two of your
Monster projects), its name and pin on an act's map, and props of your own modelled in Blender.
The game's monsters, chests and shrines come with the tiles; props you place cut a hole in the
ground they stand on, so heroes and monsters walk around them.

1. Make the layout in Blender. With the add-on's settings filled in, run the sample script, or
   do the same by hand on the **Wizard** tab of a Place project (its **Layout** box):

   ```sh
   blender -b --python studio/blender_place_sample.py -- settings.json "Sunken Reliquary.blend"
   ```

   (`settings.json` is the add-on's settings as JSON, as `blender_wizard_sample.py` takes them.)
   By hand: **New layout** makes the root empty; put the 3D cursor where a tile's corner goes
   and press **Add tile** to pick one of the game's tiles from your library (it snaps to 10 feet;
   its walkable ground is drawn so you can see where things can stand). **Import layout** brings
   in a zone file or the hideout builder's `layout.txt` instead. The four marker buttons add the
   **start**, **waypoint**, **boss** and a **way out** at the cursor; turn a marker about Z to
   face it. Any other mesh you parent to the layout is a prop: its mesh data is its kind (two
   objects with one mesh are the same prop), its rotation about Z and its uniform scale go in the
   zone, and the first picture in its material is its colour atlas (a square of 32 to 512
   pixels). Up to four kinds of prop in a place.
2. **New** on the Place shelf. Step 1: the name on the map, the act whose map it is on and the
   pin's position. Step 2: **Tiles from** "A layout in Blender" and pick the layout's root
   empty (or a zone file, or the small sample layout). Step 3: a stock boss, and whether to add
   a waypoint and a way out to town when the layout has none. Step 4: whose monsters
   (**Spawn like** a level area), how many, and your Monster projects' overlays with the share of
   the ordinary groups each takes (an Item project's overlay whose item a monster drops works
   too). Step 5: the sky (a stock world), and whether props block everything or only walking.
3. **Test in game** starts a throwaway hero at your start, at level 20. Your props stand where
   you put them; walk further in for the monsters (they come with the tiles, not the first
   room); the way out takes you to town.

From the command line the layout is the folder the add-on exports (`layout.json`, and
`props/<kind>.json` and `.rgba` for each prop):

```sh
python3 studio/studio.py new place ~/work/vault.d3studio.json --library ~/d3-library/switch \
  --set display_name="The Sunken Reliquary" --set layout_from=blender --set monster_overlay_1=$HOME/work/wisp-overlay
python3 studio/studio.py stage ~/work/vault.d3studio.json --library ~/d3-library/switch --build switch \
  --body ~/work/bodies/vault-layout --out ~/work/vault-overlay
python3 studio/studio.py launch ~/work/vault-overlay --game /path/to/build/d3
```

What it cannot do yet: a walkable floor of your own (a new tile from a Blender mesh). Props
stand on the game's tiles; the ground under each is cut, but no new ground is made. Tiles at
the outer edge of some outdoor levels keep pathing data the studio cannot rebuild, and props
cannot stand on those (the wizard says which).

## 10. Recipes: share what you made

A recipe is one small file that holds your answers and your own inputs (meshes, rigs, clips,
pictures, sounds and layouts you made in Blender), plus the names of the stock files you picked
and which copy it was made on. It holds no game file and nothing made from one: whoever opens it
builds every project again from **their own** copy, PS4 or Switch.

1. Stage the last project of what you want to share (a Place, say). It brings the projects it
   uses with it: the Item its monster drops, the Monster, the Effect of its attack.
2. **Export recipe** (below the wizard) writes `<name>.d3recipe.zip`. Before it writes anything
   it runs the same leak guard as this repository and refuses files that are not yours, paths
   of your computer, your user name or the computer's name.
3. On the other side, **Import recipe** checks it, then stages every project in turn from that
   computer's own library, for the build kind in its settings, and opens the last project.
   **Test in game** plays it.

```sh
python3 studio/studio.py recipe pack ~/work/vault-overlay --out ~/vault.d3recipe --zip
python3 studio/studio.py recipe check ~/vault.d3recipe.zip --library ~/d3-library/switch
python3 studio/studio.py recipe show ~/vault.d3recipe.zip
python3 studio/studio.py recipe build ~/vault.d3recipe.zip --library ~/d3-library/ps4 --build ps4 \
  --pack /path/to/ps4/pack --work ~/work-ps4
```

A recipe cannot carry a stock mesh you reshaped (the Look wizard's mesh edits), a stock clip you
edited (the Animation wizard) or a stock texture you painted over: those are the game's work with
your changes. Share the project file instead; the other person makes the same edit on their copy.

## 11. What you should see

| Wizard | In the game |
| --- | --- |
| Look | A monster: spawned beside the hero with your pictures. A weapon or armour: on the hero who equips the Item that uses it |
| Item | The item in the inventory: its name in orange (legendary), your icon, its affixes; equipped, its model in hand. From a monster: an orange "unidentified" drop when it dies |
| Animation | The copied monster moving with your edit (an idle stands still and plays it in a loop) |
| Sound | Your sound when the clip reaches its frame. With `D3_LOOSE_LOG=1` the build's log names `SoundBank/AssetStudio_<name>/0000.ogg` when it is first played |
| Effect | Your particles on the hero's hardpoint every few seconds, in your colours, with the light |
| Monster attacks | In your zone, your monsters attack with the new power: its range and cooldown, the effect and sound on each hit, the hero's health dropping at your damage |
| Skill | In the skill menu, your skill beside the stock one with its name, icon, description and rune; cast on monsters, your effect and damage numbers |
| Place | Your zone's name over the screen, your props where you put them (heroes cannot walk through them), the game's monsters with yours among them further in, the boss, and the way out to town |
| Recipe | The same zone, monsters, drops and props, built on another copy from the recipe alone |

## 12. When something is wrong

- **"choose a new overlay folder"**: Stage never writes into a folder that exists. Stage again
  (the add-on names each overlay by the time), or pick another `--out`.
- **"IDs taken by another project"**: two projects in one work folder want the same IDs. Leave
  **First asset ID** at its default, which is the next free block.
- **"staged for the switch-data build"**: an overlay used by another project (a Look for an
  Item, an Animation for a Sound) must be staged for the same build. Stage it again for this one.
- **The item is missing in game**: the log line `cheats: no item named …` means the build
  did not read the overlay; check the overlay folder is the one the test started with.
- **"its category already has 5 skills"**: the console skill menu shows at most five skills in a
  category. Start from a skill of another category.
- **The effect is the wrong colour**: the colour multiplies the texture's; pick a grey or white
  texture (or your own picture) for a colour of your choosing.
- **The skill's effect does not play**: the effect plays at the contact frame of the skill's
  animation; a channelled skill (a beam) has none. Start from a skill that hits once a cast.
- **The monsters never come**: they are the zone's ordinary groups, at the share you chose. Walk
  further into the zone, or raise **Share of its groups**.
- **"no free ground there"** with the `at` cheat on a prop's spot: that is the hole the prop cut,
  as it should be.
- **A recipe "holds a private detail"**: a path of your computer or your user name got into an
  answer (a name field, say). Change the answer and stage again.
- **"this copy has no Scene …"** when building a recipe: the maker used a tile your copy does not
  have (an update's tile on an older copy). Both copies need 2.7.7.
- Logs: each test writes its save folder and a `.log` beside it in your work folder.
