# D3 Ultimate Eternal Asset Studio

Open your own copy of Diablo III, browse everything the game is made of, and add your own
monsters, items, sounds and places without ever touching the original files.

> **Early work.** What is here today: the library (every file of a PS4 or Switch copy indexed,
> exported to JSON, PNG, WAV and glTF, and written back byte for byte), and the first proof:
> an animation edit sent back into the game and an original test monster built in Blender.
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
  FFmpeg for PS4 ATRAC9 and Switch Vorbis sound, and for `--pack` texture conversion.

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

| Tool | What it does |
| --- | --- |
| `studio/library.py` | The library: index, JSON export, round trip, textures, sounds, "used by" (above) |
| `studio/export_actor.py` | Exports a whole actor to glTF from a PS4 or Switch library: skinned meshes, every look, textures, every animation by name |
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
