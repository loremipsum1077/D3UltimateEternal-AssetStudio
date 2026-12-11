"""Build a local, editable Diablo breath study from a Blender actor bundle.

This is an offline approximation, not the game's material or particle runtime.
Arguments following --: bundle Maps directory, hardpoint JSON, new output .blend.
"""
import json
import math
from pathlib import Path
import random
import sys

import bpy
from mathutils import Matrix, Quaternion, Vector

maps, hardpoint_json, destination = map(Path, sys.argv[sys.argv.index("--")+1:])
if destination.exists():
    raise FileExistsError(destination)
hp = json.loads(hardpoint_json.read_text())
scene = bpy.context.scene
rig = next(obj for obj in scene.objects if obj.type == "ARMATURE")
body = next(obj for obj in bpy.context.visible_objects if obj.type == "MESH")
assert body.find_armature() == rig


def nodes_link(nt, output, input):
    nt.links.new(output, input)


def study_material(original):
    mat = original.copy()
    mat.name = "Skin • PS4 maps, Blender approximation"
    nt = mat.node_tree
    pbr = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    pbr.location = (310, 500)
    def texture(sno, title, space, y):
        node = nt.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(maps/f"{sno}.png"), check_existing=False)
        node.image.colorspace_settings.name = space
        node.label = title
        node.location = (-580, y)
        uv = nt.nodes.new("ShaderNodeUVMap")
        uv.uv_map = body.data.uv_layers[0].name
        uv.location = (-820, y)
        nodes_link(nt, uv.outputs["UV"], node.inputs["Vector"])
        return node
    n = texture(185610, "Skin detail • game bump slot", "Non-Color", 130)
    normal = nt.nodes.new("ShaderNodeNormalMap")
    normal.location = (-180, 130)
    normal.inputs["Strength"].default_value = 0.65
    normal.uv_map = body.data.uv_layers[0].name
    nodes_link(nt, n.outputs["Color"], normal.inputs["Color"])
    nodes_link(nt, normal.outputs["Normal"], pbr.inputs["Normal"])
    spec = texture(185538, "Shine • game gloss slot", "Non-Color", -160)
    contrast = nt.nodes.new("ShaderNodeMapRange")
    contrast.location = (-180, -170)
    contrast.inputs["From Max"].default_value = 0.35
    contrast.inputs["To Min"].default_value = 0.55
    contrast.inputs["To Max"].default_value = 0.29
    nodes_link(nt, spec.outputs["Color"], contrast.inputs["Value"])
    nodes_link(nt, contrast.outputs["Result"], pbr.inputs["Roughness"])
    glow = texture(186970, "Heat • game glow slot", "sRGB", -470)
    nodes_link(nt, glow.outputs["Color"], pbr.inputs["Emission Color"])
    pbr.inputs["Emission Strength"].default_value = 2.2
    mat["Note"] = "RGB bump interpretation, gloss remap and glow strength are preview approximations. Irradiance cube is not used."
    return mat


base_mat = body.data.materials[0]
shade_mat = study_material(base_mat)
body.data.materials[0] = shade_mat

# Stitch the three exported native motions at their imported timebases.
anim = rig.animation_data
clips = {t.strips[0].action.name: t.strips[0] for t in anim.nla_tracks}
anim.action = None
track = anim.nla_tracks.new()
track.name = "Breath | start, loop, recover"
limits = {}
start = 1
for phase in ("Start", "Loop", "End"):
    donor = clips[f"Diablo_FireBreath_{phase}"]
    strip = track.strips.new(phase, start, donor.action)
    strip.action_slot = donor.action_slot
    strip.blend_type = "REPLACE"
    strip.extrapolation = "NOTHING"
    strip.blend_in = 2.0 if phase != "Start" else 0
    if phase == "Loop":
        strip.repeat = 2
    limits[phase] = (strip.frame_start, strip.frame_end)
    start = math.ceil(strip.frame_end)
scene.frame_start, scene.frame_end = 1, start
loop_start, loop_end = limits["Loop"]
for name, f in (("INHALE", 1), ("IGNITE", loop_start),
                ("FADE", loop_end), ("RECOVER", scene.frame_end)):
    scene.timeline_markers.new(name, frame=round(f))

fx = bpy.data.collections.new("Breath study • editable, authored FX")
scene.collection.children.link(fx)
stage = bpy.data.collections.new("Studio lights & floor")
scene.collection.children.link(stage)


def move_to(obj, collection):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    collection.objects.link(obj)


anchor = bpy.data.objects.new("HP_Mouth • native hardpoint", None)
fx.objects.link(anchor)
anchor.empty_display_size = 0.32
anchor.empty_display_type = "ARROWS"
anchor.rotation_mode = "QUATERNION"
anchor["Source"] = "Native Diablo Appearance mouth hardpoint, used by the passive breath attachment."
x,y,z,w = hp["rotation_xyzw"]
hard = Matrix.Translation(hp["position"]) @ Quaternion((w,x,y,z)).to_matrix().to_4x4()
x,y,z,w,a,b,c,s = hp["bone_model_inverse"]
inv = Matrix.Translation((a,b,c)) @ Quaternion((w,x,y,z)).to_matrix().to_4x4() @ Matrix.Diagonal((s,s,s,1))
bone = rig.pose.bones[hp["bone"]]
local = inv @ hard
anchor_samples = {}
loop_poses = {}
prev = None
for f in range(1,scene.frame_end+1):
    scene.frame_set(f)
    pose = rig.matrix_world @ bone.matrix @ local
    anchor.location, q, _ = pose.decompose()
    if prev is not None and q.dot(prev)<0:
        q.negate()
    prev = q.copy()
    anchor.rotation_quaternion=q
    anchor.keyframe_insert("location",frame=f)
    anchor.keyframe_insert("rotation_quaternion",frame=f)
    if loop_start+2 <= f < loop_end-2:
        loop_poses[f] = (list(pose.translation), list(q @ Vector((1,0,0))))
    if f in (1,round(loop_start)+4,round(loop_start)+16,scene.frame_end):
        alternate = rig.matrix_world @ bone.matrix @ (rig.matrix_world @ bone.bone.matrix_local).inverted() @ hard
        assert (alternate.translation-pose.translation).length < 0.005
        assert (alternate.to_3x3() @ Vector((1,0,0)) - pose.to_3x3() @ Vector((1,0,0))).length < 0.005
        anchor_samples[f] = (list(pose.translation),list((q @ Vector((1,0,0))).normalized()))
assert len(anchor_samples)==4
sample = list(anchor_samples.values())
assert (Vector(sample[1][0])-Vector(sample[2][0])).length > 0.02
# Choose two actual head directions instead of assuming particular frames turn.
f0, f1 = max(((a,b) for a in loop_poses for b in loop_poses if a < b),
             key=lambda ab:(Vector(loop_poses[ab[0]][1])-Vector(loop_poses[ab[1]][1])).length)
assert (Vector(loop_poses[f0][1])-Vector(loop_poses[f1][1])).length > 0.001
for f in (f0,f1):
    scene.frame_set(f)
    p = rig.matrix_world @ bone.matrix @ local
    assert (anchor.matrix_world.translation-p.translation).length < 1e-4
    forward=(anchor.matrix_world.to_quaternion() @ Vector((1,0,0))).normalized()
    assert (forward-(p.to_quaternion() @ Vector((1,0,0))).normalized()).length < 1e-4
    anchor_samples[f]=loop_poses[f]


def make_volume(name, density, flame):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    output = nt.nodes.new("ShaderNodeOutputMaterial")
    vol = nt.nodes.new("ShaderNodeVolumePrincipled")
    output.location=(560,80)
    vol.location=(300,80)
    vol.inputs["Color"].default_value = ((0.32,0.07,0.018,1) if flame else (0.15,0.095,0.068,1))
    vol.inputs["Anisotropy"].default_value = 0.22 if flame else 0.09
    nt.links.new(vol.outputs["Volume"], output.inputs["Volume"])
    coords = nt.nodes.new("ShaderNodeTexCoord")
    coords.location=(-750,80)
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.location=(-540,80)
    noise.noise_dimensions = "4D"
    noise.inputs["Scale"].default_value = 4.8 if flame else 2.7
    noise.inputs["Detail"].default_value = 3.2
    nt.links.new(coords.outputs["Generated"], noise.inputs["Vector"])
    for frame in (1, scene.frame_end):
        noise.inputs["W"].default_value=frame*0.087
        noise.inputs["W"].keyframe_insert("default_value", frame=frame)
    ramp = nt.nodes.new("ShaderNodeMapRange")
    ramp.location=(-300,80)
    ramp.inputs["From Min"].default_value = .45 if flame else .37
    ramp.inputs["From Max"].default_value = .82
    ramp.inputs["To Max"].default_value = density
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Value"])
    nt.links.new(ramp.outputs["Result"], vol.inputs["Density"])
    if flame:
        glow = nt.nodes.new("ShaderNodeValToRGB")
        glow.location=(-220,-180)
        glow.color_ramp.elements[0].position=.43
        glow.color_ramp.elements[0].color=(0.025,0.001,0.0001,1)
        glow.color_ramp.elements[1].position=.78
        glow.color_ramp.elements[1].color=(1.0,0.51,0.10,1)
        glow.color_ramp.elements.new(.60).color=(0.85,0.105,0.004,1)
        nt.links.new(noise.outputs["Fac"], glow.inputs["Fac"])
        nt.links.new(glow.outputs["Color"], vol.inputs["Emission Color"])
        emit = nt.nodes.new("ShaderNodeMath")
        emit.operation="MULTIPLY"
        emit.inputs[1].default_value=10
        nt.links.new(ramp.outputs["Result"],emit.inputs[0])
        nt.links.new(emit.outputs[0],vol.inputs["Emission Strength"])
    return mat


def jet(name, length, spread, phase, material):
    # Watertight, irregular loft with an expanding jet body and rolled-up tip.
    verts=[]; faces=[]
    rings, sides = 27, 24
    for i in range(rings):
        u=i/(rings-1)
        center=(0.18*math.sin(8*u+phase)*u, 0.90*u**1.65+0.19*math.cos(u*11+phase)*u)
        radius = max(.025,(.12+spread*u**.72)*max(.001,1-u**8)**.61)
        for j in range(sides):
            a=j*2*math.pi/sides
            r=radius*(1+.21*math.sin(3*a+12*u+phase)+.12*math.cos(5*a-19*u+phase))
            verts.append((.1+u*length,center[0]+r*math.cos(a),center[1]+.79*r*math.sin(a)))
    for i in range(rings-1):
        for j in range(sides):
            a=i*sides+j; b=i*sides+(j+1)%sides
            faces.append((a,b,b+sides,a+sides))
    faces.extend((tuple(reversed(range(sides))),tuple(range((rings-1)*sides,rings*sides))))
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    fx.objects.link(obj)
    obj.parent=anchor
    obj.data.materials.append(material)
    return obj


core=jet("01 • hot core", 9.8, 1.55, .45, make_volume("Hot core • turbulent emission",1.6,True))
corona=jet("02 • flame tongues", 12.5, 1.74, 1.8, make_volume("Flame tongues • warm turbulence",0.45,True))
smoke=jet("03 • warm smoke", 13.9, 2.1, 3.6, make_volume("Warm smoke • lit volume",0.47,False))
energy=[(1,0),(loop_start-2,0),(loop_start+4,.7),(loop_start+12,1),
        (loop_start+21,.91),(loop_start+33,1),(loop_end-3,.83),(loop_end+9,.17),(loop_end+17,0)]
for obj in (core,corona,smoke):
    for f,v in energy:
        obj.scale=(max(.001,v),max(.001,v)**.55,max(.001,v)**.55)
        obj.keyframe_insert("scale",frame=f)

spark=bpy.data.materials.new("Embers • gold-hot")
spark.use_nodes=True
nt=spark.node_tree
nt.nodes.clear()
em=nt.nodes.new("ShaderNodeEmission")
em.inputs[0].default_value=(1,.22,.035,1)
em.inputs[1].default_value=9
out=nt.nodes.new("ShaderNodeOutputMaterial")
nt.links.new(em.outputs[0],out.inputs["Surface"])
rand=random.Random(1823)
for i in range(28):
    start_at=round(loop_start)+i
    lifespan=rand.randint(10,24)
    theta=rand.uniform(0,2*math.pi)
    spread=rand.uniform(.5,2.4)
    dist=rand.uniform(6,13)
    radius=rand.uniform(.025,.105)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1,radius=1)
    ob=bpy.context.object
    ob.name=f"Ember {i+1:02}"
    move_to(ob,fx)
    ob.parent=anchor
    ob.data.materials.append(spark)
    for dt, u in ((-1,0),(0,.02),(4,.25),(lifespan,1)):
        ob.location=(dist*u,math.cos(theta)*spread*u,math.sin(theta)*spread*u+u*u*1.4)
        size=radius*math.sin(u*math.pi)**.5 if 0<u<1 else 0
        ob.scale=(size*(1.5+u),size,size)
        ob.keyframe_insert("location",frame=start_at+dt)
        ob.keyframe_insert("scale",frame=start_at+dt)


def light(name, typ, color, power, loc, size):
    data=bpy.data.lights.new(name,typ)
    data.color=color
    data.energy=power
    if typ=="AREA": data.size=size
    else: data.shadow_soft_size=size
    ob=bpy.data.objects.new(name,data)
    stage.objects.link(ob)
    ob.location=loc
    return ob


flash=light("Breath bounce • warm cast light","POINT",(1,.19,.045),0,(2,.1,0),2)
flash.parent=anchor
for f,v in energy:
    flash.data.energy=v*2400
    flash.data.keyframe_insert("energy",frame=f)
# Find the floor strike from the mouth ray, and add low spreading heat.
impact = bpy.data.objects.new("Ground strike • follows mouth ray", None)
fx.objects.link(impact)
impact.empty_display_size = .25
roll = jet("04 • spreading ground fire", 3.1, 1.55, 2.05,
           make_volume("Ground fire • hot rolling edge", .82, True))
roll.parent = impact
roll.location.x = -0.55
foot = light("Ground spill • flame bounce", "POINT", (1,.16,.031), 0, (.60,0,.52), 1.0)
foot.parent = impact
strike = [(1, 0), (loop_start, 0), (loop_start+6, .75), (loop_start+12, 1),
          (loop_start+27, .84), (loop_end, .75), (loop_end+11, .23), (loop_end+23, 0)]
def peak(frame):
    for (fa, va), (fb, vb) in zip(strike,strike[1:]):
        if fa <= frame <= fb:
            return va+(vb-va)*(frame-fa)/(fb-fa)
    return 0
for frame in range(1,scene.frame_end+1):
    scene.frame_set(frame)
    direction=anchor.rotation_quaternion @ Vector((1,0,0))
    v=peak(frame)
    if direction.z < -.1:
        xy=anchor.location + max(0,-anchor.location.z/direction.z)*direction
        impact.location=(xy.x,xy.y,.14)
        impact.rotation_euler.z=math.atan2(direction.y,direction.x)
    else:
        v=0
    roll.scale=(max(.001,v),max(.001,v),max(.001,v)*.38)
    foot.data.energy=1300*v
    for ob, prop in ((impact,"location"),(impact,"rotation_euler"),(roll,"scale"),(foot.data,"energy")):
        ob.keyframe_insert(prop,frame=frame)

for name, pos, hue, power, size in (
    ("Key • soft neutral",(6,-15,18),(1,.82,.69),3100,11),
    ("Rim • cold",(1,9,17),(.36,.55,1),4400,8),
    ("Edge • red",(-9,-2,10),(1,.16,.07),1750,7),
    ("Fill",(-6,-14,5),(.58,.67,1),650,10),
):
    ob=light(name,"AREA",hue,power,pos,size)
    ob.rotation_euler=(Vector((0,0,8))-ob.location).to_track_quat("-Z","Y").to_euler()

bpy.ops.mesh.primitive_plane_add(size=1000)
floor=bpy.context.object
floor.name="Studio floor"
move_to(floor,stage)
floor.location.z=-.09
floor_mat=bpy.data.materials.new("Charcoal")
floor_mat.diffuse_color=(.026,.030,.040,1)
floor_mat.use_nodes=True
ground=floor_mat.node_tree.nodes.get("Principled BSDF")
ground.inputs["Base Color"].default_value=(.026,.030,.040,1)
ground.inputs["Roughness"].default_value=.78
floor.data.materials.append(floor_mat)
cam_data=bpy.data.cameras.new("Study camera")
cam=bpy.data.objects.new("Study camera",cam_data)
stage.objects.link(cam)
scene.camera=cam
cam_data.type="ORTHO"
cam_data.ortho_scale=28.5
cam.location=(9,-38,15)
cam.rotation_euler=(Vector((2.5,0,7.2))-cam.location).to_track_quat("-Z","Y").to_euler()
scene.world=bpy.data.worlds.new("Dark studio")
scene.world.use_nodes=True
scene.world.node_tree.nodes.get("Background").inputs[0].default_value=(.095,.10,.14,1)
scene.world.node_tree.nodes.get("Background").inputs[1].default_value=.45
scene.render.engine="CYCLES"
scene.cycles.samples=32
scene.cycles.use_denoising=True
scene.render.resolution_x=1280
scene.render.resolution_y=800
scene.render.resolution_percentage=100
scene.render.image_settings.file_format="PNG"
scene.view_settings.view_transform="AgX"

for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type=="VIEW_3D":
            space=area.spaces.active
            space.region_3d.view_perspective="CAMERA"
            space.region_3d.view_camera_zoom=3
            space.overlay.show_overlays=False
            space.shading.type="MATERIAL"
            # The preview uses its own warm bounce and fixed studio setup.
            space.shading.use_scene_lights=True
            space.shading.use_scene_world=True
            space.shading.use_scene_lights_render=True

scene["Preview status"] = "Editable visual study. Native PS4 poses and HP_Mouth transform; authored flame timing/particles and approximate material."
scene["Mouth pose checks"] = json.dumps(anchor_samples)
txt=bpy.data.texts.new("DIABLO BREATH • START HERE")
txt.write("Press Space to play. Timeline: inhale, ignite, fade, recover. F12 renders the selected frame.\n"
          "Skin detail, shine and emission use the original PS4 textures via an approximation.\n"
          "The flame volumes, smoke, embers and cast light are editable Blender effects, not recovered combat FX.\n"
          "The PS4 fire-breath animations have a sound cue, but no keyed particle trigger.\n"
          "The mouth anchor is the actual HP_Mouth socket, also used by the game's passive breath.\n"
          "The irradiance cube is present in the original data but not reproduced.\n")
bpy.ops.object.select_all(action="DESELECT")
rig.select_set(True)
bpy.context.view_layer.objects.active=rig
scene.frame_set(round(loop_start)+12)
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=str(destination),compress=True)
print("PREVIEW CHECKS", json.dumps({"ranges":limits,"mouth":anchor_samples,"sceneFrame":scene.frame_current}))
