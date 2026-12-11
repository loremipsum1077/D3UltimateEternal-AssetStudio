"""Author the Bell Warden mesh and export its skinned corners from Blender.

Run with -- <stock reference GLB> <new output directory>. No stock mesh is
kept in the new scene; the imported armature/actions are only test fixtures.
"""
import math
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0,str(Path(__file__).resolve().parent))
from blender_export_mesh import EXPORT_TAG, write_mesh

source, output = map(Path, sys.argv[sys.argv.index("--")+1:])
output.mkdir()
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(source))
scene = bpy.context.scene
rig = next(ob for ob in scene.objects if ob.type == "ARMATURE")
pose = rig.matrix_world.copy()
rig.parent = None
rig.matrix_world = pose
rig.name = "Bell Warden • reference rig"
for obj in list(scene.objects):
    if obj != rig:
        bpy.data.objects.remove(obj, do_unlink=True)
for t in rig.animation_data.nla_tracks:
    t.mute = True
idle = next(t.strips[0] for t in rig.animation_data.nla_tracks if t.strips[0].action.name=="Skeleton_idle_01")
rig.animation_data.action = idle.action
rig.animation_data.action_slot = idle.action_slot

palette = (
    ("Oxidized brass", (0.44,0.23,0.072), .66, .44),
    ("Worn gilding", (0.76,0.46,0.17), .74, .32),
    ("Verdigris", (0.065,0.28,0.23), .37, .57),
    ("Blackened iron", (0.11,0.13,0.16), .61, .53),
    ("Oxblood cloth", (0.26,0.046,0.071), .0, .76),
    ("Votive glass", (0.13,0.73,0.53), .05, .29),
    ("Old parchment", (0.53,0.39,0.19), .0, .83),
    ("Ash brass", (0.25,0.13,0.065), .45, .49),
)
materials=[]
for label,c,metal,roughness in palette:
    m=bpy.data.materials.new(label)
    m.diffuse_color=(*c,1)
    m.use_nodes=True
    p=m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value=(*c,1)
    p.inputs["Metallic"].default_value=metal
    p.inputs["Roughness"].default_value=roughness
    if label=="Votive glass":
        p.inputs["Emission Color"].default_value=(*c,1)
        p.inputs["Emission Strength"].default_value=.85
    materials.append(m)

parts=[]
def part(name, verts, faces, hues, weights, smooth=False):
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    bm=bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    ob=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(ob)
    for m in materials: mesh.materials.append(m)
    uv=mesh.uv_layers.new(name="Authored atlas")
    mesh.uv_layers.new(name="Auxiliary")
    for f in mesh.polygons:
        f.use_smooth=smooth
        c = hues(f.index) if callable(hues) else hues
        f.material_index=c
        for k,ell in enumerate(f.loop_indices):
            # Keep atlas coordinates inside the swatch, independent of UV seams.
            u,v=((.17,.20),(.83,.20),(.83,.80),(.17,.80))[k%4]
            uv.data[ell].uv=((c%4+u)/4,(c//4+v)/2)
    for j, name in enumerate(bones):
        used=[(idx,w[j]) for idx,w in enumerate(weights) if j in w]
        if used:
            group=ob.vertex_groups.new(name=name)
            for idx,w in used:group.add([idx],w,"REPLACE")
    mod=ob.modifiers.new("Reference rig","ARMATURE")
    mod.object=rig
    ob[EXPORT_TAG]=len(parts)+1
    parts.append(ob)
    return ob


def profile(name, axis, levels, color, weights, n=20, smooth=False):
    # Each ring is centered along an arbitrary axis. The two profile radii
    # deliberately differ on cloth and armor to avoid a cylindrical silhouette.
    direction=Vector(axis).normalized()
    e=direction.cross(Vector((0,0,1)))
    if e.length<.1: e=direction.cross(Vector((1,0,0)))
    e.normalize()
    u=direction.cross(e).normalized()
    verts=[]; faces=[]; skin=[]
    for k,(center, r1,r2) in enumerate(levels):
        for j in range(n):
            a=2*math.pi*j/n
            verts.append(tuple(Vector(center)+e*(math.cos(a)*r1)+u*(math.sin(a)*r2)))
            skin.append(weights(k,j,verts[-1]) if callable(weights) else {weights:1.0})
    for k in range(len(levels)-1):
        for j in range(n):
            a=k*n+j; b=k*n+(j+1)%n
            faces.append((a,b,b+n,a+n))
    # All intentional detail is modeled; caps close the rings for lighting.
    p0=len(verts); p1=p0+1
    verts.extend((levels[0][0],levels[-1][0]))
    for k, pos in ((0,verts[p0]),(len(levels)-1,verts[p1])):
        skin.append(weights(k,0,pos) if callable(weights) else {weights:1.0})
    for j in range(n):
        faces.extend(((p0,(j+1)%n,j),(p1,(len(levels)-1)*n+j,(len(levels)-1)*n+(j+1)%n)))
    return part(name,verts,faces,color,skin,smooth)


def vertical(name,x,y, outline,c,j,n=20,smooth=False):
    return profile(name,(0,0,1), [((x,y,z),ry,rx) for z,ry,rx in outline],c,j,n,smooth)


def rod(name,a,b,r,c,j,n=10):
    a,b=Vector(a),Vector(b)
    d=b-a
    return profile(name,d,[(a,r*.67,r*.67),(a+d*.10,r,r),
        (a+d*.90,r,r),(b,r*.7,r*.7)],c,j,n)


bones=[b.name for b in rig.data.bones]
if len(bones)!=34 or bones[18]!="Bone_51ca8663":
    raise ValueError("expected the Skeleton A reference hierarchy")
# Bell mask: flared downturned bronze lip, dark inset face and luminous slits.
vertical("Cast bell mask", .01,0,[(4.78,.59,.48),(4.88,.65,.53),(5.02,.54,.48),
        (5.32,.39,.40),(5.72,.34,.35),(5.89,.20,.24),(5.98,.13,.17)],
        lambda i: 1 if i//24 in (0,4) else 2 if i%24 in (5,13,18) else 0,5,24,True)
vertical("Bell crown ring", -.07,0,[(5.93,.14,.14),(6.01,.2,.19),(6.13,.18,.17),
                                     (6.20,.106,.11),(6.29,.08,.084)],1,5,20)
for y in (-.24,.24):
    rod("Inset jade eye",(.403,y,5.12),(.442,y*.64,5.23),.065,5,5,8)
    rod("Mask brow",(.45,y*1.14,5.23),(.467,y*.36,5.29),.064,3,5,6)
vertical("Armored chest",-.27,0,[(3.63,.43,.27),(3.95,.48,.34),(4.40,.61,.42),
          (4.65,.65,.39),(4.80,.49,.29)],lambda i: 7 if i%12 in (0,5,6,11) else 3,3,12)
for z,width in ((4.00,.37),(4.20,.41),(4.42,.46)):
    for sign in (-1,1):
        rod("Engraved chest rib",(.16,0,z-.05),(.09,width*sign,z+.14),.082,1,3,8)
vertical("Torso votive gem",.165,0,[(4.24,.07,.06),(4.38,.145,.10),(4.54,.07,.06)],5,3,8)
vertical("Braided waist",-.11,0,[(3.45,.47,.33),(3.57,.51,.36),(3.69,.48,.34)],1,1,16)
# Four independently weighted skirt panels and beaten metal settings.
for sign,hip in ((1,26),(-1,30)):
    for front in (-1,1):
        y=.34*sign; x=.19*front
        vertical("Split oxblood tabard",x,y,[(2.06,.26,.15),(2.32,.27,.15),(2.76,.21,.14),
                 (3.38,.18,.16),(3.54,.16,.17)],lambda i: 7 if i//10==0 else 4,
                 lambda k,j,v:{hip:1-k*.18,0:k*.18} if k else {hip:1},10)
        rod("Tabard brass seam",(x+front*.15,y,2.12),(x+front*.13,y,3.36),.03,1,hip,6)
for sign,shoulder,elbow,hand,hip,knee,ankle,foot in ((1,8,9,10,26,27,28,29),(-1,18,19,20,30,31,32,33)):
    y=sign
    profile("Overlapping pauldron",(0,y,0),[((-.18,y*t,4.73),a,b) for t,a,b in
            ((.34,.19,.23),(.51,.31,.40),(.79,.34,.44),(1.05,.27,.32),(1.17,.13,.18))],
            lambda i: 1 if i//14 in (0,3) else (2 if i%7==0 else 0),shoulder,14)
    rod("Upper arm strut",(-.18,.65*y,4.70),(-.18,1.59*y,4.73),.165,3,shoulder)
    rod("Lower arm strut",(-.18,1.52*y,4.73),(-.18,2.46*y,4.73),.145,3,elbow)
    profile("Beveled bronze gauntlet",(0,y,0),[((-.18,y*t,4.73),a,b) for t,a,b in
           ((1.73,.15,.17),(1.82,.27,.22),(2.13,.29,.23),(2.32,.15,.16))],
           lambda i: 1 if i//12==0 else 2 if i%6==0 else 0,elbow,12)
    rod("Closed gauntlet",(-.18,2.34*y,4.73),(-.10,2.80*y,4.73),.18,3,hand,9)
    rod("Thigh armor shaft",(-.04,.42*y,2.9),(.07,.42*y,1.54),.215,3,hip)
    profile("Knee buckle",(1,0,0),[((xx,.42*y,1.59),r,s) for xx,r,s in ((.02,.13,.16),(.16,.24,.27),(.28,.16,.18))],1,knee,12)
    rod("Shin strut",(.07,.42*y,1.57),(-.01,.42*y,.23),.15,3,knee)
    vertical("Beaten greave",.06,.42*y,[(.39,.17,.23),(.52,.19,.21),(1.26,.235,.23),(1.42,.14,.16)],
             lambda i: 1 if i//12 in (0,2) else 0,knee,12)
    profile("Broad iron sabaton",(1,0,0),[((x,.42*y,z),r,s) for x,z,r,s in
             ((-.28,.22,.16,.17),(-.15,.19,.25,.18),(.46,.15,.25,.14),(.66,.13,.19,.10))],
             lambda i: 1 if i//12==2 else 3,ankle,12)
# Hammered censer on the shield hand, and a striker on the sword hand.
rod("Censer brace",(-.15,-2.38,4.74),(-.10,-2.72,4.14),.09,1,20)
vertical("Hanging ritual censer",-.06,-2.70,[(3.17,.11,.11),(3.31,.26,.26),
         (3.48,.37,.37),(3.82,.37,.37),(3.96,.23,.23),(4.12,.11,.11)],
         lambda i: 1 if i//18 in (1,3) else (5 if i%3==0 else 0),20,18)
rod("Striker handle",(-.16,2.65,4.19),(-.16,2.65,5.69),.091,7,10)
profile("Carillon striker",(1,0,0),[((x,2.65,5.69),r,r) for x,r in
       ((-.63,.12),(-.55,.21),(-.25,.23),(.12,.225),(.33,.153),(.42,.09))],
       lambda i: 1 if i//12 in (0,3) else 0,10,12)

# Rest geometry only: the stock mesh was deleted before authoring.
bpy.context.view_layer.update()
corners,triangles=write_mesh(rig,parts,output/"mesh.json")
scene.frame_start=1
scene.frame_end=60
scene.frame_set(12)
for scr in bpy.data.screens:
    for area in scr.areas:
        if area.type=="VIEW_3D":
            sp=area.spaces.active
            sp.region_3d.view_rotation=Vector((-.65,1,-.19)).to_track_quat("-Z","Y")
            sp.region_3d.view_location=(0,0,3.2)
            sp.region_3d.view_distance=11
            sp.region_3d.view_perspective="ORTHO"
            sp.overlay.show_overlays=False
            sp.shading.color_type="MATERIAL"
            sp.shading.show_cavity=True
            sp.shading.cavity_type="BOTH"
bpy.ops.wm.save_as_mainfile(filepath=str(output/"Bell Warden.blend"),compress=True)
print("AUTHORED",len(parts),"mesh parts",corners,"skinned corners",triangles,"triangles")
