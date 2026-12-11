# D3 Ultimate Eternal Asset Studio

Open your own copy of Diablo III, browse everything the game is made of, and add your own
monsters, items, sounds and places without ever touching the original files.

> **Early work.** What is here today: the library (every file of a PS4 or Switch copy indexed,
> exported to JSON, PNG, WAV and glTF, and written back byte for byte), the **D3 Studio**
> Blender add-on with a library browser, and wizards for a new **monster** made in Blender
> (its own stats, drops, zone and attacks), **looks**, **items**, **animation**, **sound**,
> **effects** and player **skills**, each tested in game with one button. Places are browsable
> now and get their wizard next.
> See [the roadmap](docs/ROADMAP.md) for where it is going.

## Your own copy

**D3 Ultimate Eternal Asset Studio contains no part of Diablo III.** It reads the copy you own, and everything
it exports or builds stays on your computer. Recipes you share will hold only your own work and
the IDs of game assets, so others rebuild them from their own copies.

This repository never holds game files, game assets, exported models, textures or sounds, or
encryption keys. A leak guard enforces that on every commit and in CI:

```sh
git config core.hooksPath .githooks   # once per clone: check every commit
python3 tools/leak_guard.py --all     # check the whole tree
```

## What it works with

- **Diablo III: Eternal Collection 2.7.7 console data**, PS4 or Switch: the PS4 game folder
  (base game and update, or the `.zar` archives) as
  [NSD3Recomp](https://github.com/loremipsum1077/NSD3Recomp)'s setup prepares it, or the
  Switch's `romfs` folder (with `exefs` beside it for sound).
- **The 2.7.7 type tables** (`types277.json`), which an NSD3Recomp Loose Files build writes
  when run with `D3_DUMP_TYPES=<path>`. The library reads every file through them.
- **[NSD3Recomp](https://github.com/loremipsum1077/NSD3Recomp)** checked out next to this
  repository (or `D3_RECOMP_DIR` set to it). The studio uses its archive reader and PS4 pack
  writer rather than keeping copies, and the game loads the studio's output through its Loose
  Files mod.
- **Blender** (tested with 5.3.1) for modelling, rigging, painting and animation. The studio is a
  Blender add-on; it does not replace Blender.
- Python 3.10 or newer with NumPy (texture decoding; NSD3Recomp's PS4 tools need it too).
  FFmpeg for PS4 ATRAC9 and Switch Vorbis sound export, for `--pack` texture conversion, and for
  converting sound files from the command line (Blender converts them itself).

```
your-folder/
  D3UltimateEternal-AssetStudio/   this repository
  NSD3Recomp/                      the recomp (tools/port10, tools/ps4)
```

## The library

`studio/library.py` indexes a copy once (a few seconds) and then exports from it. The index
and everything exported go to a folder you choose outside any Git checkout.

```sh
cd studio
python3 library.py index --copy /path/to/romfs --out ~/d3-library/switch --types /path/to/types277.json
python3 library.py groups ~/d3-library/switch                 # SNO counts per group
python3 library.py search ~/d3-library/switch skeleton
python3 library.py export ~/d3-library/switch --id Actor/Skeleton_A --format json --out ~/d3-export
python3 library.py export ~/d3-library/switch --group Power --all --format json --out ~/d3-export
python3 library.py roundtrip ~/d3-library/switch --report ~/d3-export/roundtrip.json
python3 library.py textures ~/d3-library/switch --all --out ~/d3-export
python3 library.py sounds ~/d3-library/switch --all --out ~/d3-export
python3 library.py refs ~/d3-library/switch                   # build the "used by" graph
python3 library.py uses ~/d3-library/switch Actor/Skeleton_A --depth 2 --summary
python3 library.py used-by ~/d3-library/switch Actor/Skeleton_A
python3 export_actor.py Skeleton_A --library ~/d3-library/switch --out-dir ~/d3-export/Skeleton_A
```

- **index** finds the platform (PS4: `sce_sys`, `eboot.bin` or `.zar`; Switch: `romfs`),
  orders the base, language and patch archives as the game does, and reads CoreTOC and every
  hotfix TOC in place. It records each SNO's group, id, name, archive and size.
- **export --format json** writes any file of any group as JSON through the type tables, with
  field names from the decompilation when it sits beside NSD3Recomp (`D3_DECOMP_DIR`).
- **roundtrip** reads every file, writes it back from its JSON and compares byte for byte.
- **textures** decodes Switch NVN block-linear and PS4 tiled textures (BC1, BC2, BC3, RGBA8,
  RGB5A1, R8; cube maps and volumes as strips) to PNG without FFmpeg.
- **sounds** writes WAV from Switch FMOD ADPCM and Vorbis banks and PS4 ATRAC9 banks, and
  from the music files.
- **refs / uses / used-by** answer what a file refers to and what refers to it.
- **export_actor.py --library** exports a whole actor from either copy to glTF.

## Making a monster

1. Build the add-on and install it: `python3 studio/build_blender_addon.py ~/d3_studio.zip`, then in
   Blender **Edit → Preferences → Add-ons → Install from Disk**, and enable **D3 Studio**.
2. In its settings choose this checkout, NSD3Recomp, your library (above), a work folder outside
   Git, and the build to test with: an NSD3Recomp build with the Cheats and Loose Files mods, and
   whether it reads Switch data or the PS4 pack (then also the pack folder).
3. Model, rig and animate your monster in Blender: every mesh skinned to one armature (up to 34
   bones), a square colour atlas, and actions for idle and attack (walk and death are optional).
   `studio/blender_cinder_wisp.py` builds a complete example scene from scratch.
4. Open **3D View → Sidebar (N) → D3 Studio**. On **Library**, pick the Monster shelf, search for
   the stock monster yours should behave like, and press **Make a monster like this** (or
   **Export to Blender** first to see it next to yours, with its clips).
5. The **Wizard** tab walks through seven steps: name and asset IDs; body, rig and clips (with
   the attack's contact frame); stats (health, damage and experience as multiples of the stock
   monster's, type, family, gold); drops (a treasure class); its attack (a Power file of its own
   from a stock one, with damage, range, cooldown, effect and sound, which its AI uses); where it lives
   (a new zone that borrows a level's monsters, and what share of them become yours); review.
   **Validate** checks a step, **Next** checks it and goes on.
6. **Stage** writes the new files to a private overlay in the work folder. **Stage and test in
   game** also starts the build on it with a new throwaway save and hero, straight in your
   monster's zone, and spawns one beside the hero. Your saves and the game's files are untouched.

The answers are kept in a small project file (**Save project**): your inputs and the IDs of the
stock files you picked, no game data, so it can be shared and rebuilt from another copy. The same
wizards run from the command line:

```sh
cd studio
python3 studio.py shelves                      # every shelf, and which have wizards
python3 studio.py steps monster
python3 studio.py new monster ~/wisp.d3studio.json --library ~/d3-library/switch --set display_name="Cinder Wisp"
python3 studio.py validate ~/wisp.d3studio.json --library ~/d3-library/switch --build switch --body ~/wisp-body
python3 studio.py stage ~/wisp.d3studio.json --library ~/d3-library/switch --build switch --body ~/wisp-body --out ~/wisp-overlay
python3 studio.py launch ~/wisp-overlay --game /path/to/build/d3
```

## Looks, items, animation, sound, effects and skills

Six more wizards work the same way, each on its shelf: **Look** (a stock actor with new
pictures or a reshaped body), **Item** (a new item with its own name in every language, icon,
affixes, rarity and drop source), **Animation** (a stock clip edited in Blender and written back
on its rig, with its events), **Sound** (a sound file as a new bank, played by a clip),
**Effect** (a particle system with your colours and texture, and a light, previewed in Blender)
and **Skill** (a new player skill for one class: name, description, damage, cost, cooldown,
icon, effect, sound and one rune, in the game's skill menu). Try each, from a fresh clone to the
game: [docs/TRYING-THE-WIZARDS.md](docs/TRYING-THE-WIZARDS.md).

Adding a wizard for another shelf: [docs/ADDING-A-SHELF.md](docs/ADDING-A-SHELF.md).

| Tool | What it does |
| --- | --- |
| `studio/library.py` | The library: index, JSON export, round trip, textures, sounds, "used by" (above) |
| `studio/export_actor.py` | Exports a whole actor to glTF from a PS4 or Switch library: skinned meshes, every look, textures, every animation by name |
| `studio/export_glb.py` | Exports one skinned mesh and a clip to glTF |
| `studio/animation.py`, `studio/blender_track.py` | Reads native animations and writes a bone's translation track back from Blender |
| `studio/blender_studio.py`, `studio/build_blender_addon.py` | The D3 Studio Blender add-on: settings, library browser, every shelf's wizard, Stage and test |
| `studio/wizard/` | The wizard framework (project file, steps, validator, overlay, ID registry, test launch) and the Monster (with its Attacks step), Look, Item, Animation, Sound, Effect and Skill wizards |
| `studio/texture_writer.py`, `studio/material_writer.py`, `studio/names.py` | Shared writers: textures (Switch and PS4 layouts, mips), material copies, names in every language |
| `studio/clip_writer.py`, `studio/sound_writer.py` | Clips written back on a stock rig, with events; sound banks of Ogg Vorbis samples |
| `studio/effect_writer.py`, `studio/blender_effect_preview.py` | Particles, lights and effect groups from stock ones; the effect's preview in Blender |
| `studio/power_writer.py` | Power files from stock ones (damage, range, area, cooldown, cost, icon, contact effect) and the AI states that use them |
| `studio/thumbnails.py` | Texture and actor pictures for the library browser, cached in the library |
| `studio/studio.py` | The wizards from the command line |
| `studio/blender_body.py` | Exports a body, rig and clips from Blender for a wizard |
| `studio/actor_body.py`, `studio/actor_rig.py` | Write an original mesh, rig, hardpoints and clips under new asset IDs |
| `studio/blender_wizard_sample.py` | Makes a sample monster only through the add-on's buttons (the phase 2 gate) |
| `studio/blender_bell_warden.py`, `studio/blender_cinder_wisp.py` | Two sample monsters authored from scratch in Blender |

Step-by-step commands and what each step was tested on: [docs/PROOF-NOTES.md](docs/PROOF-NOTES.md).

## Tests

The tests use small synthetic files only; no game data is needed.

```sh
D3_RECOMP_DIR=../NSD3Recomp python3 -B -m unittest discover -s studio -v
python3 -B -m unittest discover -s tools -v
```

## Licence

GPL-3.0, like NSD3Recomp, whose tools this builds on. See [LICENSE](LICENSE).
Diablo is a trademark of Blizzard Entertainment. This project is not affiliated with Blizzard.
