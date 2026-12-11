"""The Sunken Reliquary: a sample layout for the Place wizard, made with the add-on's Place tools.

    blender -b --python blender_place_sample.py -- SETTINGS.json "Sunken Reliquary.blend"

SETTINGS.json is blender_wizard_sample.py's (the add-on's settings; answers are not read). The
script presses New layout, adds a dozen Cathedral tiles from your own library with Add tile
(only their names and positions are kept; the footprints are drawn from your copy), puts the
start, a boss and a way out with Add marker, and makes two props of its own: a banded pillar
(twice) and a low altar, each with a small painted atlas. No part of any game file is in the
props. Open the file and run the Place wizard with "Tiles from: A layout in Blender", or run
blender_wizard_sample.py on it with --shelf place.
"""
import json
import math
import sys
from pathlib import Path

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
settings, out = json.loads(Path(args[0]).read_text()), Path(args[1]).resolve()
if "d3_studio" not in bpy.context.preferences.addons:
    bpy.ops.preferences.addon_enable(module="d3_studio")
prefs = bpy.context.preferences.addons["d3_studio"].preferences
for key in ("studio", "recomp", "library", "types", "game", "build_kind", "pack", "work"):
    if settings.get(key):
        setattr(prefs, key, settings[key])
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)

context = bpy.context
scene = context.scene
assert bpy.ops.d3studio.place_layout() == {"FINISHED"}
root = context.view_layer.objects.active
root.name = "Sunken Reliquary"
TILES = (("trDun_Cath_E_Entrance_02", 480, 240), ("trDun_Cath_NSW_01", 480, 480),
         ("trDun_Cath_SE_02", 240, 480), ("trDun_Cath_NE_Hall_01", 720, 480),
         ("trDun_Cath_SEW_02", 240, 720), ("trDun_Cath_NS_01", 480, 720),
         ("trDun_Cath_NEW_01", 720, 720), ("trDun_Cath_SW_Hall_01", 240, 960),
         ("trDun_Cath_NSE_01", 480, 960), ("trDun_Cath_NW_Hall_01", 720, 960),
         ("trDun_Cath_EW_02", 480, 1200), ("trDun_Cath_W_01", 480, 1440))
for name, x, y in TILES:
    scene.cursor.location = (x, y, 0)
    assert bpy.ops.d3studio.place_tile("EXEC_DEFAULT", choice=name) == {"FINISHED"}, name
for kind, x, y, angle in (("start", 545, 400, 90), ("boss", 560, 1260, 270), ("exit", 525, 400, 90)):
    scene.cursor.location = (x, y, 0)
    assert bpy.ops.d3studio.place_marker(kind=kind) == {"FINISHED"}
    context.view_layer.objects.active.rotation_euler.z = math.radians(angle)


def atlas(name, size, paint):
    image = bpy.data.images.new(name, size, size, alpha=True)
    px = []
    for y in range(size):
        for x in range(size):
            px += paint(x / size, y / size)
    image.pixels.foreach_set(px)
    image.pack()
    return image


def material(name, image):
    mat = bpy.data.materials.new(name)
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = image
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    mat.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def box(name, w, d, h, mat):
    """A box standing on z = 0, its sides mapped to the atlas's middle."""
    mesh = bpy.data.meshes.new(name)
    v = [(-w, -d, 0), (w, -d, 0), (w, d, 0), (-w, d, 0), (-w, -d, h), (w, -d, h), (w, d, h), (-w, d, h)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    mesh.from_pydata(v, [], f)
    uv = mesh.uv_layers.new()
    for poly in mesh.polygons:
        for k, li in enumerate(poly.loop_indices):
            uv.data[li].uv = ((.25, .75, .75, .25)[k], (.1, .1, .9, .9)[k])
    mesh.materials.append(mat)
    mesh.update()
    return mesh


stone = atlas("Pillar atlas", 64, lambda u, v: (.85, .62, .16, 1) if .44 <= v < .56 else
              (.42 + .05 * ((int(u * 8) + int(v * 8)) % 2), .40, .46, 1))
slab = atlas("Altar atlas", 64, lambda u, v: (.30, .22, .40, 1) if v > .8 else (.55, .50, .45, 1))
pillar = box("pillar", 4, 4, 18, material("Pillar", stone))
altar = box("altar", 8, 4, 5, material("Altar", slab))
for mesh, x, y, angle, scale in ((pillar, 585, 440, 0, 1), (pillar, 585, 520, 45, 1),
                                 (altar, 600, 600, 30, 1.5)):
    obj = bpy.data.objects.new(mesh.name, mesh)
    scene.collection.objects.link(obj)
    obj.parent = root
    obj.location = (x, y, 0)
    obj.rotation_euler.z = math.radians(angle)
    obj.scale = (scale,) * 3
bpy.ops.wm.save_as_mainfile(filepath=str(out))
print("saved", out, "layout", root.name)
