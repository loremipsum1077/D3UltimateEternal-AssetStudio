"""Cinder Wisp: an original four-joint sample monster, built from scratch in Blender.

    blender --background --factory-startup --python blender_cinder_wisp.py -- "Cinder Wisp.blend"

Its body, rig, atlas and its four clips (hover, flare, drift, gutter) are all made here; no
part of any game file is used. Open the file and run the Monster wizard in the D3 Studio
sidebar, or blender_wizard_sample.py to run it unattended.
"""
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene
data=bpy.data.armatures.new("Cinder Wisp joints")
rig=bpy.data.objects.new("Cinder Wisp",data)
scene.collection.objects.link(rig)
rig.select_set(True)
bpy.context.view_layer.objects.active=rig
bpy.ops.object.mode_set(mode="EDIT")
for name,center in (("Core",(0,0,0)),("Crown",(0,0,3.2)),
                    ("LeftShard",(0,-1.3,2.4)),("RightShard",(0,1.3,2.4))):
    b=data.edit_bones.new(name)
    b.head,b.tail=center,Vector(center)+Vector((0,.5,0))
    if name!="Core":
        b.parent=data.edit_bones["Core"]
bpy.ops.object.mode_set(mode="OBJECT")

colors=((.065,.11,.16),(.22,.39,.57),(.95,.26,.06),(.99,.68,.22))
materials=[]
for name,rgb in zip(("Basalt","Oxide","Ember","Gold"),colors):
    mat=bpy.data.materials.new(name)
    mat.diffuse_color=(*rgb,1)
    mat.use_nodes=True
    p=mat.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value=(*rgb,1)
    p.inputs["Metallic"].default_value=.32
    p.inputs["Roughness"].default_value=.48
    if name in ("Ember","Gold"):
        p.inputs["Emission Color"].default_value=(*rgb,1)
        p.inputs["Emission Strength"].default_value=.46
    materials.append(mat)

def shape(name,joint,center,levels,tints,n=8):
    x,y,z=center
    verts=[(x+r*math.cos(k*math.tau/n+a),y+r*math.sin(k*math.tau/n+a),z+dz)
           for dz,r,a in levels for k in range(n)]
    # Distinct angular silhouettes and closed ends, not Warden geometry.
    faces=[tuple(reversed(range(n)))]
    for j in range(len(levels)-1):
        faces.extend((j*n+k,j*n+(k+1)%n,(j+1)*n+(k+1)%n,(j+1)*n+k) for k in range(n))
    faces.append(tuple((len(levels)-1)*n+k for k in range(n)))
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    for mat in materials:
        mesh.materials.append(mat)
    uv=mesh.uv_layers.new(name="Atlas")
    for p in mesh.polygons:
        color=tints[(p.index//n)%len(tints)]
        p.material_index=color
        for k,loop_idx in enumerate(p.loop_indices):
            u,v=((.18,.16),(.82,.16),(.82,.84),(.18,.84))[k%4]
            uv.data[loop_idx].uv=((color+u)/4,v)
    group=obj.vertex_groups.new(name=joint)
    group.add(list(range(len(verts))),1.0,"REPLACE")
    mod=obj.modifiers.new("Wisp rig","ARMATURE")
    mod.object=rig

shape("Cinder core","Core",(0,0,0),[(.8,.14,0),(1.25,.56,.1),(2.25,.77,0),(2.56,.60,0),(2.88,.20,.1)],
      (0,0,1,2),8)
shape("Fractured crown","Crown",(0,0,3),[(0,.19,0),(.18,.77,.1),(.44,.60,.1),(.97,.13,0)],
      (0,2,3),8)
for side,joint in ((-1,"LeftShard"),(1,"RightShard")):
    shape(joint,joint,(0,1.3*side,2.4),[(-.96,.11,0),(-.40,.31,.3),(0,.47,.2),(.35,.31,.4),(.73,.09,0)],
          (1,0,2,3),5)
for sign in (-1,1):
    shape("Glowing face vent","Core",(.63,.24*sign,2.15),[(-.19,.03,0),(-.08,.123,0),(.11,.114,0),(.15,.035,0)],
          (2,3,2),6)

def action(title,channels):
    anim=rig.animation_data_create()
    anim.action=None
    for b in rig.pose.bones:
        b.rotation_mode="XYZ"
        b.rotation_euler=(0,0,0)
        b.location=(0,0,0)
    for joint,effect,keys in channels:
        b=rig.pose.bones[joint]
        for frame,val in keys:
            setattr(b,effect,val)
            b.keyframe_insert(data_path=effect,frame=frame,group=joint)
    clip=anim.action
    clip.name=title
    clip.use_fake_user=True
    return clip

idle=action("Wisp · Hover",[
    ("Core","location",[(1,(0,0,0)),(25,(0,0,.31)),(49,(0,0,0))]),
    ("Crown","rotation_euler",[(1,(0,0,-.12)),(25,(.12,-.11,.2)),(49,(0,0,-.12))]),
    ("LeftShard","rotation_euler",[(1,(0,.14,0)),(25,(-.18,.04,.26)),(49,(0,.14,0))]),
    ("RightShard","rotation_euler",[(1,(0,-.14,0)),(25,(.18,-.04,-.26)),(49,(0,-.14,0))]),
])
attack=action("Wisp · Flare",[
    ("Core","location",[(1,(0,0,0)),(23,(0,0,.72)),(34,(0,0,-.29)),(50,(0,0,0))]),
    ("Crown","rotation_euler",[(1,(0,0,-.12)),(23,(0,-.61,.1)),(31,(0,.63,-.11)),(50,(0,0,-.12))]),
    ("LeftShard","location",[(1,(0,0,0)),(23,(0,.53,.52)),(31,(.12,-.62,-.33)),(50,(0,0,0))]),
    ("RightShard","location",[(1,(0,0,0)),(23,(0,-.53,.52)),(31,(.12,.62,-.33)),(50,(0,0,0))]),
])
walk=action("Wisp · Drift",[
    ("Core","location",[(1,(0,0,.1)),(13,(.18,0,.3)),(25,(0,0,.1))]),
    ("Crown","rotation_euler",[(1,(.2,0,-.12)),(13,(.3,.08,.05)),(25,(.2,0,-.12))]),
    ("LeftShard","rotation_euler",[(1,(0,.3,0)),(13,(-.1,.1,.3)),(25,(0,.3,0))]),
    ("RightShard","rotation_euler",[(1,(0,-.3,0)),(13,(.1,-.1,-.3)),(25,(0,-.3,0))]),
])
death=action("Wisp · Gutter",[
    ("Core","location",[(1,(0,0,0)),(10,(0,0,.5)),(36,(0,0,-2.6))]),
    ("Crown","rotation_euler",[(1,(0,0,0)),(10,(.4,.2,.6)),(36,(1.4,.3,2.4))]),
    ("LeftShard","location",[(1,(0,0,0)),(36,(.4,-1.6,-1.2))]),
    ("RightShard","location",[(1,(0,0,0)),(36,(.4,1.6,-1.2))]),
])
rig.animation_data.action=idle
rig.animation_data.action_slot=idle.slots[0]
scene.frame_end=50
scene.render.fps=30
scene.timeline_markers.new("Flare contact",frame=31)

atlas=bpy.data.images.new("Wisp color atlas",width=64,height=64,alpha=True)
atlas.pixels[:]=[v for y in range(64) for x in range(64)
                 for v in (*[c*(.86+.12*math.sin(y*.6+x*.27)**2) for c in colors[x//16]],1)]
atlas.pack()
atlas.use_fake_user=True
scene.frame_set(17)
for scr in bpy.data.screens:
    for area in scr.areas:
        if area.type=="VIEW_3D":
            sp=area.spaces.active
            sp.region_3d.view_location=(0,0,2)
            sp.region_3d.view_rotation=Vector((-.9,.7,-.3)).to_track_quat("-Z","Y")
            sp.region_3d.view_distance=7.5
            sp.region_3d.view_perspective="ORTHO"
            sp.shading.color_type="MATERIAL"
            sp.overlay.show_overlays=False
            sp.show_region_ui=True
out,=sys.argv[sys.argv.index("--")+1:]
bpy.ops.wm.save_as_mainfile(filepath=str(Path(out).resolve()),compress=True)
