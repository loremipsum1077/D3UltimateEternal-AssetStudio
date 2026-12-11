# D3 Ultimate Eternal Asset Studio

Open your own copy of Diablo III, browse everything the game is made of, and add your own
monsters, items, sounds and places without ever touching the original files.

> **Early work.** What is here today is the first proof: one PS4 actor exported to Blender,
> an animation edit sent back into the game, and an original test monster built in Blender.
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

- **Diablo III: Eternal Collection 2.7.7 console data**: a PS4 copy prepared by
  [NSD3Recomp](https://github.com/loremipsum1077/NSD3Recomp)'s setup today; Switch data is next.
- **[NSD3Recomp](https://github.com/loremipsum1077/NSD3Recomp)** checked out next to this
  repository (or `D3_RECOMP_DIR` set to it). The studio uses its archive reader and PS4 pack
  writer rather than keeping copies, and the game loads the studio's output through its Loose
  Files mod.
- **Blender** (tested with 5.3.1) for modelling, rigging, painting and animation. The studio is a
  Blender add-on; it does not replace Blender.
- Python 3.10 or newer; FFmpeg for texture conversion.

```
your-folder/
  D3UltimateEternal-AssetStudio/   this repository
  NSD3Recomp/                      the recomp (tools/port10, tools/ps4)
```

## What works today

| Tool | What it does |
| --- | --- |
| `studio/export_actor.py` | Exports a whole PS4 actor to glTF: skinned meshes, every look, textures, every animation by name |
| `studio/export_glb.py` | Exports one skinned mesh and a clip to glTF |
| `studio/animation.py`, `studio/blender_track.py` | Reads native animations and writes a bone's translation track back from Blender |
| `studio/blender_panel.py`, `studio/build_blender_addon.py` | The "D3 Assets" Blender add-on: actor, animation and attack, validate, stage a private overlay |
| `studio/import_warden.py`, `studio/native_warden.py` | Stage an original mesh, rig and clips under new asset IDs |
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
