# Asset Studio: PS4-data GLB export and native animation editing

The native animation editor reads the little-endian PS4 Diablo III 2.7.7 (animation version 130) definition,
lists bone hashes and clip rates, and exports/reimports an individual bone's
translation keys. Rotation, scale, rigs, geometry, effects and gameplay events
are unchanged and not yet editable. No original asset data is bundled.

From the repository root, with an animation from your own local PS4 data:

```sh
python3 studio/animation.py /tmp/clip.ani
python3 studio/animation.py /tmp/clip.ani --bone 0 > /tmp/keys.json
# Edit the frames and xyz arrays. Keep source-binding fields unchanged.
python3 studio/animation.py /tmp/clip.ani --bone 0 \
  --import-track /tmp/keys.json --out /tmp/edited.ani
```

Use `--permutation` for other variants. To shift every key by a fixed amount
without editing JSON, substitute `--translate X Y Z` for `--import-track`.
Frame indices and offsets are in native animation coordinates; the exporter does
not infer Blender units or map bone hashes to rig names. The writer appends a
full-precision translation block and updates just that curve descriptor.
Bindings include the donor's SHA-256, SNO, permutation, bone and timebase to
reject loading a stale edit into a different body. The tool never overwrites
existing outputs.

For in-game testing, use a disposable profile and an isolated Loose Files
mount. Put an override under `Anim/<existing-id>.ani` in that mount so the
original archive remains untouched. Do not regenerate the live PS4 pack or
write into its index. If your selected test mount includes `data.d3pack` with
the same path, a sibling disk file may not win; check the actual mount and
`D3_FS_TRACE=1` for this specific file. If marked read-ahead, establish where
its bytes originated rather than assuming disk. Confirm playback, not just
the open, and revert in a fresh process without the edit.

Run the fixture tests without game data:

```sh
python3 -B -m unittest discover -s studio -v
```

## Export a packed skinned mesh and clip to Blender

Use the Appearance file from a PS4-data desktop pack and a native version-130
animation for the same rig. This first exporter reads one high-detail skinned
subobject at a time and keeps the packed vertices, normals, both UV sets,
triangle indices, bone palette weights, inverse bind transforms, and sampled
clip at its native rate.

```sh
python3 studio/export_glb.py /path/to/pack/Appearance/ID.app \
  /tmp/clip.ani --subobject 0 --out /tmp/preview.glb
```

Open it via Blender's File → Import → glTF 2.0. Check your object's appearance
variant before assuming subobject 0 is the stock gameplay look. Optionally
specify `--pack /path/to/pack --look N` to wire up the local diffuse map;
`--all-looks` includes GLB material variants. Use `--add-clip` for each
additional compatible animation file at permutation zero. Playback is
sampled at native-frame boundaries and is not a proof of exact between-frame
parity.

Blender 5.3.1 opened the skeleton's stock and edited idle exports: each rig
had 34 bones and each preview mesh had 2,480 vertices. At five sampled frames
the evaluated edited mesh followed the authored +3 Z shift with less than
0.000002 native units of maximum vertex error, after accounting for the
side-by-side display offset. The stock mesh also moved over the clip.
This checks the visible result, not just scene import or bone channels.

## Export the supported parts of a whole PS4 actor

```sh
python3 studio/export_actor.py ACTOR_NAME --pack /path/to/pack \
  --cpk /path/to/CoreCommon.cpk --cpk /path/to/Common.cpk \
  --cpk /path/to/ClientCommon.cpk --cpk /path/to/Act1.cpk \
  --all-looks --out-dir /path/to/new/local/actor-export
```

List the staged CPKs in preference order, highest priority first. Use the
archives containing the actor, its AnimSet chain, clips, and CoreTOC; another
actor can need different archives. Requires FFmpeg for block-compressed
texture conversion. The export follows the indexed actor's real Appearance
and AnimSet references and emits one GLB per supported packed skinned
high-detail subobject. Every supported clip permutation is included by
name. Shared animation data is read without assuming every permutation
stores a second copy. Tracks match by bone hash. Extra clip bones are ignored; rig bones absent
from a clip stay at their parent-relative bind pose.

With `--all-looks`, each GLB keeps alternative slot bindings using
`KHR_materials_variants`, and identical bindings share one material.
Decoded 2D maps also appear once by SNO in `Maps/`, since a Blender glTF
import may not expose maps that aren't wired into a shader. The default
material is an approximation with the original diffuse map, not a port
of the game's shader. `export-report.json` records eligible animation
references, skipped data, and missing or unsupported maps. The tool does
not yet reproduce environment cubemaps, gameplay cues, lighting shader
passes, cloth, scene geometry, maps, or all possible actor asset groups.
Keep generated GLBs, images, reports and .blend files out of Git.

On PS4 data, Skeleton_A exported three packed meshes, 15 looks, 35 distinct
2D maps, and 58 animation permutations from 44 distinct AnimSet references.
All three GLBs loaded in Blender 5.3.1 with a 34-bone rig and all 58 actions
each. Two referenced six-face environment maps were reported but not
decoded. This validates one actor end to end, not every asset family.

## Write one Blender pose-translation edit back to the game

Import two copies of the same stock GLB into a clean Blender scene. Keep one
rig and action untouched, including the rig object's orientation and scale.
Give the edited rig its own action. Set the timeline to the source clip's
frame count and rate; move a non-root bone in **Pose Mode** and key Location
on the edited rig. Keep its rotation and scale unchanged.

```sh
blender -b /tmp/edit.blend --python-exit-code 1 \
  --python studio/blender_track.py -- /path/to/pack/Appearance/ID.app \
  /tmp/clip.ani --reference 'Stock Rig' --edited 'Edited Rig' \
  --bone-hash 01234567 --out /tmp/from-blender.json

python3 studio/animation.py /tmp/clip.ani \
  --bone BONE_INDEX --import-track /tmp/from-blender.json --out /tmp/edited.ani
```

Use the hash from the `Bone_01234567` name, and the native index printed by
Blender for `BONE_INDEX`. If the clip is not permutation zero, give both
commands the matching `--permutation`. The exporter samples the evaluated
pose, checks the reference against the original clip, and converts the pose
change from Blender's bone basis into the game's parent-relative coordinates.
It writes only the named translation track; edits to other bones, rotations,
geometry, and attack behavior are not carried back. Try in a private
Loose Files mount as described above.

## Next implementation gates

1. Verify bind, weights, timing and sample poses on a second rig in game,
   and broaden write-back beyond one translation track. Keep attack
   contact and audio cues in a separately bound authored file.
2. Write a genuinely original skinned mesh with a separate asset ID and play an
   imported idle and attack without replacing any stock monster. Treat additive
   registration and same-path overrides as separate tests.
3. In parallel with the art work, prove an original attack sequence on a stock
   test rig: telegraph, contact, recover, and no hit if cancelled before
   contact. Combine the two only after each test passes.

### First runtime result

On an existing Mac Metal PS4-data QA build, a private Loose Files mount loaded
an edited skeleton idle clip from disk. A scratch-only playback sampler
observed the matching first translation key with exactly the authored +3 Z
offset. A fresh control process without the override sampled the stock key,
and the regular baseline/edited/reverted runs all spawned the skeleton and
rendered the scene. This validates one translation-track write-back, not
new rigs, rotation/scale encoding, a GLB round trip, or a current-release QA
matrix. No stock files, live save, or runtime hooks are part of this change.

### Blender-to-game result

A shield-arm lift authored in Blender 5.3.1 was exported as a native
translation track. Fresh Mac Metal PS4-data runs spawned the same skeleton
in the Cathedral. At frame 16 the stock animation sampled approximately
`(0, -0.410939, -0.107170)` and the edited animation sampled
`(0, -1.060939, 0.672830)`, matching the Blender export to within one
millionth of a native unit. The edited run traced a direct Loose Files read;
the control did not. The other 33 bone translation tracks remained
unchanged. This proves a single location edit on a stock rig, not rotation
write-back, new mesh import, or an original attack.

## Diablo shaded breath study (Blender only)

From an existing Diablo actor bundle, with the default body visible and the
animation actions imported into one rig, build a **new** Blender scene:

```sh
python3 studio/preview_bindings.py /path/to/pack/Appearance/123655.app \
  --sno 123655 --hardpoint HP_Mouth > /tmp/mouth.json
blender -b /path/to/Diablo.blend --python-exit-code 1 \
  --python studio/blender_breath_preview.py -- \
  /path/to/actor-export/Maps /tmp/mouth.json /tmp/Diablo-Breath-Study.blend
```

This scene uses the native start, loop and end motions, and follows the PS4
model's `HP_Mouth` rigid offset on its animated bone. The particle timing,
flame, smoke, ground spill and lighting are authored Blender previews, not a
recovered game cast. The three FireBreath animation definitions have one
sound event and no keyed flame effect. A separate passive breath particle
uses the same mouth attachment in the actor definition. The separately named
Lightning Breath has its own cast animation and effect groups; do not infer
that the FireBreath clips trigger it.

The preview reads the game's bump, gloss and glow maps, with an approximate
Blender normal interpretation, roughness conversion and emission response.
It does not reproduce the native shader or six-face irradiance map.
The selected take, camera, emitters and lighting stay editable.

The narrow Particle reader in `preview_bindings.py` requires an explicit
`archive` or `staged` source. The PS4-only pack can preserve version 192 in
the header while inserting an empty ParticleQuad field into the body.
Compared matching raw/staged passive and Lightning Breath particles for
texture IDs and curve sizes. Those checks do not reproduce native blending,
life curves, or full particle playback.

## Bell Warden: author, edit, and stage a new skinned mesh

This first import path is deliberately bound to the Skeleton A reference
rig and one material/shader template. Bell Warden's 47 mesh pieces and
texture atlas are authored; the local donor supplies the rig, animations,
material/shader setup, collision and monster behavior. The display name
and combat behavior still come from the donor. The new actor, appearance
and texture do not replace any of the three stock IDs.

```sh
blender --background --factory-startup --python-exit-code 1 \
  --python studio/blender_bell_warden.py -- \
  /path/to/skeleton-export/Appearance_15379_Mesh_2.glb /tmp/warden-authoring
blender --background '/tmp/warden-authoring/Bell Warden.blend' --python-exit-code 1 \
  --python studio/blender_export_mesh.py -- /tmp/warden-edited.json
python3 studio/import_warden.py --mesh /tmp/warden-edited.json \
  --pack /path/to/PS4-pack --cpk /path/to/PS4/CoreCommon.cpk --out /tmp/warden-overlay
```

Use a new scratch output each time. Keep the mesh's named vertex groups,
UV atlas, and rest rig intact. The exporter reads editable mesh geometry
(not arbitrary modifiers) and accepts one to three influences per vertex.
The runtime writer uses packed skin weights and checks the generated model
through the existing reader. It also decodes the staged atlas to verify
that its pixels match the authored input. The GPU buffers can be appended
to the file, but the mesh descriptors and palette must stay in the
model's contiguous metadata region. The staging script needs the PS4
packer's normal Python dependencies.

Point a private PS4-data build at the overlay with `D3_SNO_DIR`, use a
disposable `D3_SAVE_DIR`, and enable Cheats. In a test world, spawn
`AssetStudio_BellWarden` next to `Skeleton_A`. The private index registers
the actor, appearance and texture as three new typed SNOs. Tracing confirms
which files are actually loaded. The overlay links to the unchanged PS4
pack, so it must stay local; do not redistribute generated files or add
them to Git. This is not a custom rig, attack or shader import.

## Bell Warden: independently authored bones and clips

Run this from the mesh-only Blender scene above to rebind the Warden to 16
authored joints and build its editable Warden Vigil and Carillon Slam actions:

```sh
blender -b '/tmp/warden-authoring/Bell Warden.blend' --python-exit-code 1 \
  --python studio/blender_warden_rig.py -- /tmp/warden-rig
```

Open `Bell Warden - Native Rig.blend` to edit the rig or either action.
Choose the action in the Action Editor. The timeline marker **Slam Contact**
controls the strike frame; **Slam End** controls the last frame. Save, then
export the updated scene to a new directory and stage it:

```sh
blender -b '/tmp/warden-rig/Bell Warden - Native Rig.blend' --python-exit-code 1 \
  --python studio/blender_warden_rig.py -- /tmp/warden-edit --export-existing
python3 studio/native_warden.py --blender /tmp/warden-edit \
  --pack /path/to/PS4-pack --cpk /path/to/PS4/CoreCommon.cpk \
  --out /tmp/warden-native-overlay
python3 -m unittest discover -s studio -v
```

This packs short clips (fewer than 256 frames) with Blender-sampled local
translation, rotation and uniform scale. There are three additional IDs:
Anim 910310 (idle), Anim 910311 (slam), AnimSet 910312. The model keeps the
local donor's material and geometry storage template, but replaces its
serialized bone hierarchy and bind data. It does not copy the donor's
bone-indexed hardpoints or ragdoll configuration. The actor still points
to a stock AnimTree and Monster definition. No custom locomotion, death
animations, or actor population injection are included. The generated
overlay is local to the PS4 profile; keep it out of Git.

### Private combat test

Run the PS4-data build with a fresh save, Cheats enabled, and
`D3_ASSET_STUDIO_WARDEN=1`. These commands go through the existing
`cheats/commands.txt` developer tool, not the regular game UI:

- `warden spawn`: place one calm Warden near the local test hero.
- `warden slam`: start a swing. The ground target locks at windup. Before
  the hit, move away to dodge or use `warden cancel` to abort on demand.
  A dead or crowd-controlled Warden also loses a pending strike.
- `warden auto` / `warden hold`: turn the stationary guarding behavior on
  or off. In guard mode it repeats when the hero is nearby, after recovery.

The attack uses the authored clip's contact frame and the game's native
damage API. The dev encounter has one hero target and uses a fixed test
hit; it is not a campaign encounter, a standalone Power asset, or a
multiplayer feature. It has no custom ground marker, sound or VFX yet.
Trace output distinguishes windup, contact, dodge, cancellation and
recovery. Spawning `Skeleton_A` still uses its own rig and attacks.

## Blender app workflow: new actor to a private preview

Build the source-only add-on zip:

```sh
python3 studio/build_blender_addon.py '/tmp/D3 Asset Studio.zip'
```

In Blender, open **Edit → Preferences → Add-ons → Install from Disk**,
choose the zip, and enable **Diablo III Asset Studio**. In its preferences,
set the checkout containing these tools, your staged PS4 2.7.7 pack, and
its own CoreCommon.cpk once. Keep those machine-specific paths in add-on
preferences if you plan to share your .blend.

Open **3D View → Sidebar (N) → D3 Assets**:

1. **Actor:** choose the armature and a unique asset name and first ID.
   All meshes skinned to that armature are exported, with their first UV
   map and one to three weights per vertex. Assign an authored square
   RGBA color atlas, or use the sample swatches while blocking it out.
2. **Animation and attack:** choose two single-armature actions, their
   ending frames, and one attack contact frame. **Windup** and **Impact**
   jump to those poses in the viewport. Set the attack footprint,
   trigger range, damage, and delay.
3. **Local preview:** choose a new overlay folder outside Git and the
   donor pack. **Validate** checks the mesh, rig, packed clips, atlas,
   and name/ID collisions without writing an overlay. **Stage Actor**
   writes an additive overlay that links the same stock inputs rather
   than duplicating the pack. It does not modify the original pack.

Launch the private PS4-data test build with the overlay as `D3_SNO_DIR`,
Cheats enabled, a fresh `D3_SAVE_DIR`, and
`D3_ASSET_STUDIO=1`. Write
`asset spawn`, then `asset auto` through the developer commands file to
test the actor as a guard. `asset slam`, `asset cancel`, and `asset hold`
can drive exact cases. `warden` remains an alias. The selected overlay's
versioned record supplies the actor and attack IDs and impact settings;
the contact time comes from the staged clip. No rebuild is needed to
change those values or switch to another authored actor.

The sample builder `blender_cinder_wisp.py` produces a second editable
scene from scratch, with four joints, a custom atlas and an 8% contact
hit. It has no Warden meshes, bones or clips. Profiles are single-actor
for now. This is still a local PS4 asset-authoring route, not arbitrary
native shader authoring, a new production AI tree, a published encounter,
or a generic existing-SNO import browser. The next useful UI milestones
are an existing-actor browser and an attack effects track with attach
point, cue, and cancellation behavior.
