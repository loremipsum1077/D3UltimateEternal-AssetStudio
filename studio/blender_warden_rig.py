"""Rebind the authored Warden scene to its own armature and export idle/slam clips.

Blender --background 'Bell Warden.blend' --python-exit-code 1 \
    --python blender_warden_rig.py -- new-output-dir
"""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from blender_export_mesh import EXPORT_TAG, write_mesh

# Ordered parent-first, in the editable model's world units. No stock bones
# or actions are imported into this rig. The old indices are only for
# transferring the artist's existing mesh weights to the authored hierarchy.
JOINTS = (
    ("Root", None, (0, 0, 0)),
    ("Waist", "Root", (-.1, 0, 3.55)),
    ("Chassis", "Waist", (-.24, 0, 3.7)),
    ("Bell", "Chassis", (.02, 0, 4.82)),
    ("PortShoulder", "Chassis", (-.18, -.62, 4.73)),
    ("PortElbow", "PortShoulder", (-.18, -1.56, 4.73)),
    ("Censer", "PortElbow", (-.18, -2.42, 4.73)),
    ("StarboardShoulder", "Chassis", (-.18, .62, 4.73)),
    ("StarboardElbow", "StarboardShoulder", (-.18, 1.56, 4.73)),
    ("Striker", "StarboardElbow", (-.18, 2.42, 4.73)),
    ("PortHip", "Waist", (-.04, -.42, 3.52)),
    ("PortKnee", "PortHip", (.07, -.42, 1.55)),
    ("PortFoot", "PortKnee", (-.01, -.42, .24)),
    ("StarboardHip", "Waist", (-.04, .42, 3.52)),
    ("StarboardKnee", "StarboardHip", (.07, .42, 1.55)),
    ("StarboardFoot", "StarboardKnee", (-.01, .42, .24)),
)
TRANSFER = dict(zip((0, 1, 3, 5, 18, 19, 20, 8, 9, 10, 30, 31, 32, 26, 27, 28),
                    (x[0] for x in JOINTS)))


def decompose(m):
    t, q, scale = m.decompose()
    if max(scale)-min(scale) > .0001 or min(scale) <= 0:
        raise ValueError("native clip needs positive uniform scale")
    return [q.x, q.y, q.z, q.w, *t, sum(scale)/3]


def local(bone, attr):
    m = getattr(bone, attr).copy()
    return getattr(bone.parent, attr).inverted() @ m if bone.parent else m


def create_rig(parts):
    donor = parts[0].find_armature()
    if donor is None or len(donor.data.bones) != 34 or donor.data.bones[18].name != "Bone_51ca8663":
        raise ValueError("expected an original mesh-only Warden scene")
    rename = {donor.data.bones[i].name: "BW_" + x for i, x in TRANSFER.items()}
    data = bpy.data.armatures.new("Warden joints")
    rig = bpy.data.objects.new("Bell Warden rig", data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    for name,parent,head in JOINTS:
        b = data.edit_bones.new("BW_" + name)
        b.head, b.tail = head, Vector(head) + Vector((0,.40,0))
        if parent:
            b.parent = data.edit_bones["BW_" + parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.show_in_front = True
    for part in parts:
        for group in part.vertex_groups:
            group.name = rename[group.name]
        for mod in part.modifiers:
            if mod.type == "ARMATURE":
                mod.object, mod.name = rig, "Bell Warden skin"
    bpy.data.objects.remove(donor, do_unlink=True)
    # This output is a new authored scene: strip unused donor art carried
    # over by the initial GLB import, including packed images with fake users.
    materials = {m for part in parts for m in part.data.materials if m is not None}
    for mat in list(bpy.data.materials):
        if mat not in materials and mat.users <= int(mat.use_fake_user):
            bpy.data.materials.remove(mat)
    for image in list(bpy.data.images):
        if image.users <= int(image.use_fake_user):
            bpy.data.images.remove(image)
    return rig


def make_clip(rig, name, assignments):
    for b in rig.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0,0,0)
        b.location = (0,0,0)
    rig.animation_data_create().action = None
    for joint, keys in assignments.items():
        b = rig.pose.bones["BW_" + joint]
        for frame, angles in keys:
            b.rotation_euler = tuple(math.radians(x) for x in angles)
            b.keyframe_insert(data_path="rotation_euler", frame=frame+1, group=b.name)
    action = rig.animation_data.action
    action.name = name
    action.use_fake_user = True
    slot = rig.animation_data.action_slot
    for fcurve in action.layers[0].strips[0].channelbag(slot).fcurves:
        for k in fcurve.keyframe_points:
            k.handle_left_type = k.handle_right_type = "AUTO_CLAMPED"
    return action,slot


def sample_clip(rig, action, frames, name):
    scene = bpy.context.scene
    data=rig.animation_data
    saved,slot=data.action,data.action_slot
    previous=scene.frame_current
    tracks=[]
    try:
        data.action=action
        data.action_slot=action.slots[0]
        for f in range(frames):
            scene.frame_set(f+1)
            tracks.append([decompose(local(b, "matrix")) for b in rig.pose.bones])
        return dict(name=name, fps=scene.render.fps, poses=tracks)
    finally:
        data.action=saved
        if saved:
            data.action_slot=slot
        scene.frame_set(previous)


def export(rig, parts, out):
    scene=bpy.context.scene
    frames=scene.frame_end
    if scene.frame_start!=1 or not 2<=frames<256 or scene.render.fps_base!=1:
        raise ValueError("use frames starting at 1, ending before 256, and integer FPS")
    idle=bpy.data.actions["Warden Vigil"]
    slam=bpy.data.actions["Carillon Slam"]
    last=scene.timeline_markers["Slam End"].frame
    contact=scene.timeline_markers["Slam Contact"].frame
    if not 1<contact<last<=frames:
        raise ValueError("set Slam Contact strictly before Slam End inside the timeline")
    a=sample_clip(rig,idle,frames,idle.name)
    b=sample_clip(rig,slam,last,slam.name)
    b["contact"]=contact-1
    joints=[dict(name=j.name,parent=j.parent.name if j.parent else None,
                 rest=decompose(local(j,"matrix_local"))) for j in rig.data.bones]
    out.mkdir()
    write_mesh(rig,parts,out/"mesh.json")
    (out/"rig.json").write_text(json.dumps(dict(joints=joints, idle=a, slam=b),allow_nan=False))


def main(out, edited=False):
    scene=bpy.context.scene
    parts=sorted((ob for ob in scene.objects if ob.type=="MESH" and ob.get(EXPORT_TAG)),
                 key=lambda ob:int(ob[EXPORT_TAG]))
    if not parts:
        raise ValueError("no editable mesh pieces")
    if edited:
        export(parts[0].find_armature(),parts,out)
        return
    rig=create_rig(parts)
    idle,slot=make_clip(rig,"Warden Vigil",{
        "Bell": [(0,(0,0,-5)),(17,(9,-33,13)),(41,(-5,15,-6)),(60,(0,0,-5))],
        "PortShoulder": [(0,(47,0,0)),(29,(48,0,0)),(60,(47,0,0))],
        "StarboardShoulder": [(0,(-51,0,0)),(30,(-46,0,0)),(60,(-51,0,0))],
        "PortElbow": [(0,(-9,0,0)),(60,(-9,0,0))],
        "StarboardElbow": [(0,(13,0,0)),(60,(13,0,0))],
    })
    make_clip(rig,"Carillon Slam",{
        "Chassis": [(0,(0,0,0)),(21,(0,-14,-18)),(28,(0,37,12)),(55,(0,0,0))],
        "Bell": [(0,(0,0,-5)),(21,(-8,-22,-18)),(28,(0,30,4)),(32,(0,-8,-2)),(55,(0,0,-5))],
        "PortShoulder": [(0,(47,0,0)),(21,(22,0,-6)),(28,(38,0,4)),(55,(47,0,0))],
        "StarboardShoulder": [(0,(-51,0,0)),(21,(48,0,16)),(28,(-29,-5,-48)),(55,(-51,0,0))],
        "PortElbow": [(0,(-9,0,0)),(28,(-20,0,0)),(55,(-9,0,0))],
        "StarboardElbow": [(0,(13,0,0)),(21,(55,0,5)),(28,(29,0,16)),(55,(13,0,0))],
    })
    rig.animation_data.action = idle
    rig.animation_data.action_slot = slot
    scene.render.fps = 30
    scene.frame_end = 61
    scene.timeline_markers.new("Slam Contact",frame=29)
    scene.timeline_markers.new("Slam End",frame=56)
    scene.frame_set(18)
    export(rig,parts,out)
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"Bell Warden - Native Rig.blend"),compress=True)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out",type=Path)
    parser.add_argument("--export-existing",action="store_true")
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    main(args.out,args.export_existing)
