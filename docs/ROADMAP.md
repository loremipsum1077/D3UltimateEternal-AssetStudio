# Roadmap

Six phases take the first proof to a 1.0 studio. Each phase ends at a gate checked in game
before the next one starts. Tick items as they land.

## Phase 0: set up the repository

- [x] Repository with the own-copy rule, licence and `.gitignore`
- [x] Leak guard: pre-commit hook and CI check that refuse game files, exports and keys
- [x] Proof tools moved in from the first experiment
- [x] Tests run in CI with no game data
- [ ] Game-side test hooks (overlay test actor, `asset` cheat commands) in NSD3Recomp
- [x] Name: D3 Ultimate Eternal Asset Studio (works with both the PS4 and Switch copies)
- [ ] Gate: leak guard blocks a planted file in CI; repository made public

## Phase 1: the library

- [x] Point at a PS4 or Switch copy and read CPK, .zar and CoreTOC in place
- [x] Export every data group (64 in the 2.7.7 copies) to JSON through the game's type tables
- [x] Round trip: an unchanged file reads and writes back byte for byte, every group (gate)
- [x] Textures to PNG from PS4 tiling
- [x] Textures to PNG from Switch NVN packages
- [x] Sound to WAV from ATRAC9 and Vorbis
- [x] Whole-actor glTF export on Switch data
- [x] Search index and "used by" graph

## Phase 2: the Monster wizard

- [x] Blender add-on (D3 Studio): library browser with shelves, search, uses/used-by and Export to Blender
- [x] Thumbnail previews in the browser (done in phase 3, with the look shelf)
- [x] Wizard framework: declared steps and fields, shared validator, saved project file, a writer per shelf
- [x] Every shelf in the browser; shelves without a wizard yet say which phase brings it
- [x] One-button private test launch (overlay plus throwaway save and hero, the new monster spawned)
- [x] Monster wizard: start from a stock monster, bring mesh, rig and clips from Blender
- [x] Own Monster and AnimTree files instead of borrowing the donor's
- [x] New monster spawns in a zone, not only through cheats (NSD3Recomp zone `monster` lines)
- [x] Gate: passes on PS4 and Switch data (Cinder Wisp, made through the add-on)

## Phase 3: looks, items, animation and sound

- [x] Shared writers: textures, material templates, names (StringList), ID registry
- [x] Look and reskin wizard
- [x] Item wizard: name, slot, affixes, rarity, drop source
- [x] Full rotation and scale clip write-back on stock rigs (Animation wizard)
- [x] Sound bank writer (Vorbis), and a decision on ATRAC9 for PS4 data: none needed, the
  recomp plays Ogg Vorbis samples on PS4 data too ([TRYING-THE-WIZARDS.md](TRYING-THE-WIZARDS.md))
- [ ] Gate: a tester outside the team makes one of each from the docs
  ([TRYING-THE-WIZARDS.md](TRYING-THE-WIZARDS.md); followed from a clean clone, fresh Blender
  profile and work folder on PS4 and Switch data; waiting for an outside tester)

## Phase 4: effects and skills

- [x] Particle and EffectGroup writer with a Blender preview (Effect wizard)
- [x] Real Power files and AI for monster attacks (the Monster wizard's Attacks step)
- [x] Skill wizard for player powers, one rune first: in the skill menu and on the skill bar
- [x] Gate: a new monster with a new attack and effect plays in a normal zone, no cheats
  (PS4 and Switch data; [TRYING-THE-WIZARDS.md](TRYING-THE-WIZARDS.md) sections 6 to 8)

## Phase 5: places, sharing and 1.0

- [x] Place shelf built on NSD3Recomp's hideout and zone builders: tiles laid out in Blender
  (or a zone file), start, waypoint, boss, ways out, your monsters among the zone's, name and
  map pin ([TRYING-THE-WIZARDS.md](TRYING-THE-WIZARDS.md) section 9)
- [x] New scene meshes inside tile layouts, as static props: your Blender mesh and atlas, with
  the tile's walkable ground cut under it so heroes and monsters go around it
- [ ] A new walkable tile from a Blender floor mesh. Not done: it needs new nav cells and
  squares from the mesh (navzone writes and rebuilds both, so that half is there), plus a scene
  appearance, collision mesh and minimap picture of its own, which no writer makes yet
- [x] Recipe files that rebuild from another player's own copy (`studio.py recipe`, and Export
  and Import recipe in the add-on; section 10)
- [x] Gate: a recipe made on PS4 data rebuilds and plays on a Switch copy (a Place with a
  wizard-made monster that drops a wizard-made item, with an effect on its attack and two
  props; built from the recipe alone on a clean clone, fresh Blender profile and work folders,
  and played on Switch data; and the reverse, Switch to PS4)
- [ ] 1.0 release (prepared: [RELEASE-NOTES-1.0.md](RELEASE-NOTES-1.0.md) and
  [RELEASE-CHECKLIST.md](RELEASE-CHECKLIST.md); the release itself waits for the owner)

Not in 1.0: new shader code, online play with custom assets, new hero classes.
