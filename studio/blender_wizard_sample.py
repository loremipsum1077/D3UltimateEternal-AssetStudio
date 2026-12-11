"""Make a sample through the D3 Studio add-on only, as a user would click it.

    blender -b "Cinder Wisp.blend" --python blender_wizard_sample.py -- SETTINGS.json
        [--shelf monster] [--image PICTURE.png ...] [--test] [--preview FRAME.png]

SETTINGS.json holds the add-on's settings (studio, recomp, library, game, build_kind, pack,
work) and the sample's answers ({"answers": {field: value}}), for example the Cinder Wisp's
(blender_cinder_wisp.py makes its scene). --image opens a picture in Blender first, as the
Image Editor's Open does (named by its file name), for an image field. The script enables the
add-on, presses New on the shelf, fills each step's fields and presses Next through every step,
then Stage, or with --test "Stage and test in game", and waits for the test's commands to
reach the game. --preview presses "Preview in Blender" (the Effect wizard) after staging and
renders the preview's middle frame to FRAME.png.
Run it with a Blender profile of its own (BLENDER_USER_SCRIPTS, BLENDER_USER_CONFIG) so your
own settings are not touched. Nothing is written inside a Git checkout.
"""
import json
import sys
import time
from pathlib import Path

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
settings = json.loads(Path(args[0]).read_text())
test = "--test" in args
shelf = args[args.index("--shelf") + 1] if "--shelf" in args else "monster"
preview = args[args.index("--preview") + 1] if "--preview" in args else None
for i, a in enumerate(args):
    if a == "--image":
        bpy.data.images.load(str(Path(args[i + 1]).resolve()))

if "d3_studio" not in bpy.context.preferences.addons:
    try:
        bpy.ops.preferences.addon_enable(module="d3_studio")
    except Exception:  # noqa: BLE001
        pass
if "d3_studio" not in bpy.context.preferences.addons:
    raise SystemExit("install the add-on first: build_blender_addon.py, then Blender's "
                     "Install from Disk (the gate script does it in a profile of its own)")
prefs = bpy.context.preferences.addons["d3_studio"].preferences
for key in ("studio", "recomp", "library", "types", "game", "build_kind", "pack", "work"):
    if settings.get(key):
        setattr(prefs, key, settings[key])

scene = bpy.context.scene
state = scene.d3_studio
state.shelf = shelf
assert bpy.ops.d3studio.new_project(shelf=shelf) == {"FINISHED"}
studio = sys.modules["d3_studio"]
runner = studio.Studio.runners[scene.name]
answers = settings["answers"]


def fill(step):
    for f in step.fields:
        if f.key not in answers:
            continue
        v = answers[f.key]
        if f.kind == "stock":
            ref = studio.Studio.gamedata.ref(f.group, v)
            v = studio.stock_text(ref)
        elif f.kind == "choice":
            v = str(v)
        setattr(scene.d3_studio_fields, studio.prop_name(shelf, f.key), v)


for i, step in enumerate(runner.wizard.steps):
    fill(step)
    print(f"step {i + 1}: {step.title}")
    if i == len(runner.wizard.steps) - 1:
        break
    bpy.ops.d3studio.step(direction="next")
    if state.step != i + 1:
        for issue in state.issues:
            print("  ", issue.level, issue.text)
        raise SystemExit(f"stopped at step {i + 1}")

try:
    result = bpy.ops.d3studio.test() if test else bpy.ops.d3studio.stage()
except RuntimeError as err:
    print(err)
    result = {"CANCELLED"}
for issue in state.issues:
    print("  ", issue.level, issue.text)
print(state.status)
if result != {"FINISHED"}:
    raise SystemExit("staging failed")
print("overlay", state.last_overlay)
if preview:
    for issue in state.issues:
        print("  ", issue.level, issue.text)
    if bpy.ops.d3studio.preview() != {"FINISHED"}:
        raise SystemExit("the preview failed")
    print(state.status)
    scene.frame_set((scene.frame_start + scene.frame_end) // 2)
    scene.render.filepath = str(Path(preview).resolve())
    scene.render.resolution_x, scene.render.resolution_y = 960, 540
    bpy.ops.render.render(write_still=True)
    print("preview", scene.render.filepath)
if test:
    proc, save = studio.Studio.last_test
    print("save", save)
    # The add-on sends the test's commands once the game has a hero in it, from a thread of
    # Blender's: Blender stays open until they are sent.
    if proc.studio_sender is not None:
        proc.studio_sender.join(600)
    print("commands sent" if getattr(proc, "studio_sent", False) else "the commands were not sent")
