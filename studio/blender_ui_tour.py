"""Screenshots of every D3 Studio panel and wizard step, from Blender's own window.

    blender SCENE.blend --python blender_ui_tour.py -- SETTINGS.json OUT_FOLDER [--shelf monster ...]

Run Blender normally (not -b), with a profile of its own (BLENDER_USER_SCRIPTS and
BLENDER_USER_CONFIG) and the add-on installed in it. SETTINGS.json is the add-on's settings
and a shelf's answers, as blender_wizard_sample.py takes them ({"answers": {...}}, or
{"answers": {"monster": {...}, "item": {...}}} for several shelves). The tour opens the
sidebar on D3 Studio, then takes a picture of: the settings box with nothing chosen, the
library tab after a search with a file's details, and each step of each shelf's wizard with
its answers filled in, after Validate. It presses only the add-on's own buttons and writes
nothing but the pictures (and, for the review step, nothing at all: it does not stage).
Blender quits when the tour is done. For the developers' visual pass; the pictures show
names from your library, so keep them out of Git.
"""
import json
import sys
from pathlib import Path

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
settings = json.loads(Path(args[0]).read_text())
out = Path(args[1])
out.mkdir(parents=True, exist_ok=True)
shelves_wanted = [args[i + 1] for i, a in enumerate(args) if a == "--shelf"] or ["monster"]


def view3d():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                region = next(r for r in area.regions if r.type == "UI")
                return window, area, region
    raise SystemExit("no 3D view in this file")


def shot(name):
    window, area, _ = view3d()
    with bpy.context.temp_override(window=window, area=area):
        bpy.ops.wm.redraw_timer(type="DRAW", iterations=1)     # draw what changed first
        bpy.ops.screen.screenshot_area(filepath=str(out / f"{name}.png"))
    print("shot", name, flush=True)


def settle():
    """Two of Blender's redraws, so the picture shows what the last button changed."""
    yield
    yield


def answers_for(shelf):
    a = settings.get("answers", {})
    return a.get(shelf, a) if isinstance(a.get(shelf), dict) else (a if shelf == "monster" else {})


def actions():
    window, area, region = view3d()
    area.spaces[0].show_region_ui = True
    try:
        region.active_panel_category = "D3 Studio"
    except (AttributeError, TypeError):
        pass
    prefs = bpy.context.preferences.addons["d3_studio"].preferences
    for key in ("studio", "recomp", "library", "types", "game", "build_kind", "pack", "work"):
        setattr(prefs, key, "" if key != "build_kind" else "switch")
    yield from settle()
    shot("00-settings-empty")
    for key in ("studio", "recomp", "library", "types", "game", "build_kind", "pack", "work"):
        if settings.get(key):
            setattr(prefs, key, settings[key])
    scene = bpy.context.scene
    state = scene.d3_studio
    studio = sys.modules["d3_studio"]
    yield from settle()
    shot("01-library-empty")
    for shelf in shelves_wanted:
        state.tab = "library"
        state.shelf = shelf
        state.search = settings.get("search", {}).get(shelf, "") if isinstance(settings.get("search"), dict) else ""
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.d3studio.search()
        # Select the first file that has a preview (an actor, a texture), as a user would.
        pick = next((i for i, r in enumerate(state.results)
                     if r.group in ("Actor", "Textures", "Appearance")), 0)
        state.result = pick
        yield from settle()
        yield from settle()
        shot(f"10-{shelf}-library")
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.d3studio.new_project(shelf=shelf)
        runner = studio.Studio.runners[scene.name]
        answers = answers_for(shelf)
        for i, step in enumerate(runner.wizard.steps):
            for f in step.fields:
                if f.key in answers:
                    v = answers[f.key]
                    if f.kind == "stock":
                        v = studio.stock_text(studio.Studio.gamedata.ref(f.group, v))
                    elif f.kind == "choice":
                        v = str(v)
                    setattr(scene.d3_studio_fields, studio.prop_name(shelf, f.key), v)
            with bpy.context.temp_override(window=window, area=area, region=region):
                bpy.ops.d3studio.step(direction="check")
            yield from settle()
            shot(f"11-{shelf}-step{i + 1}-{step.key}")
            if i < len(runner.wizard.steps) - 1:
                with bpy.context.temp_override(window=window, area=area, region=region):
                    bpy.ops.d3studio.step(direction="next")
                if state.step != i + 1:
                    yield from settle()
                    shot(f"11-{shelf}-step{i + 1}-{step.key}-stopped")
                    break
    bpy.ops.wm.quit_blender()


_tour = actions()


def tick():
    try:
        next(_tour)
        _, area, region = view3d()
        try:
            region.active_panel_category = "D3 Studio"    # the sidebar's tab, before each redraw
        except (AttributeError, TypeError):
            pass
        area.tag_redraw()
    except StopIteration:
        return None
    except Exception as err:  # noqa: BLE001 - a tour step failed: say so and stop Blender
        import traceback
        traceback.print_exc()
        print("tour failed:", err, flush=True)
        bpy.ops.wm.quit_blender()
        return None
    return 1.5


if "d3_studio" not in bpy.context.preferences.addons:
    bpy.ops.preferences.addon_enable(module="d3_studio")
bpy.app.timers.register(tick, first_interval=3.0)
