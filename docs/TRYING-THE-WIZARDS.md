# Trying the wizards

This walks through each of the studio's wizards once, from a fresh clone to seeing the result in
the game. It takes about an hour the first time, most of it indexing your copy and building the
game. Everything you make stays private: it goes into an overlay folder in your work folder that
only a test build reads. Nothing in your game copy or your saves changes.

You need your own copy of Diablo III: Eternal Collection 2.7.7 (PS4 or Switch). Nothing from the
game is in this repository; every file the wizards write is built from your copy.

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

## 6. What you should see

| Wizard | In the game |
| --- | --- |
| Look | A monster: spawned beside the hero with your pictures. A weapon or armour: on the hero who equips the Item that uses it |
| Item | The item in the inventory: its name in orange (legendary), your icon, its affixes; equipped, its model in hand. From a monster: an orange "unidentified" drop when it dies |
| Animation | The copied monster moving with your edit (an idle stands still and plays it in a loop) |
| Sound | Your sound when the clip reaches its frame. With `D3_LOOSE_LOG=1` the build's log names `SoundBank/AssetStudio_<name>/0000.ogg` when it is first played |

## 7. When something is wrong

- **"choose a new overlay folder"**: Stage never writes into a folder that exists. Stage again
  (the add-on names each overlay by the time), or pick another `--out`.
- **"IDs taken by another project"**: two projects in one work folder want the same IDs. Leave
  **First asset ID** at its default, which is the next free block.
- **"staged for the switch-data build"**: an overlay used by another project (a Look for an
  Item, an Animation for a Sound) must be staged for the same build. Stage it again for this one.
- **The item is missing in game**: the log line `cheats: no item named …` means the build
  did not read the overlay; check the overlay folder is the one the test started with.
- Logs: each test writes its save folder and a `.log` beside it in your work folder.
