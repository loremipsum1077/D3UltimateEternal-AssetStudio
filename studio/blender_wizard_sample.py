"""Make a sample monster only through the D3 Studio add-on, as a user would click it.

    blender -b "Cinder Wisp.blend" --python blender_wizard_sample.py -- SETTINGS.json [--test]

SETTINGS.json holds the add-on's settings (studio, recomp, library, game, build_kind, pack,
work) and the sample's answers ({"answers": {field: value}}), for example the Cinder Wisp's
(blender_cinder_wisp.py makes its scene). The script enables the add-on, presses New on the
Monster shelf, fills each step's fields and presses Next through every step, then Stage, or
with --test "Stage and test in game", and waits for the test's commands to reach the game.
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
state.shelf = "monster"
assert bpy.ops.d3studio.new_project(shelf="monster") == {"FINISHED"}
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
        setattr(scene.d3_studio_fields, studio.prop_name("monster", f.key), v)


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

result = bpy.ops.d3studio.test() if test else bpy.ops.d3studio.stage()
for issue in state.issues:
    print("  ", issue.level, issue.text)
print(state.status)
if result != {"FINISHED"}:
    raise SystemExit("staging failed")
print("overlay", state.last_overlay)
if test:
    proc, save = studio.Studio.last_test
    print("save", save)
    # The add-on sends the test's commands once the game has a hero in it, from a thread of
    # Blender's: Blender stays open until they are sent.
    if proc.studio_sender is not None:
        proc.studio_sender.join(600)
    print("commands sent" if getattr(proc, "studio_sent", False) else "the commands were not sent")
