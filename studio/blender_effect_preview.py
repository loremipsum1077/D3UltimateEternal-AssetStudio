"""The Effect wizard's preview in Blender: the answers' particles as glowing cards over time.

A thin bpy layer over effect_writer.simulate (pure Python): each particle is a camera-facing
card in the "D3 Studio preview" collection, keyed frame by frame (place, size, colour) and
hidden outside its life, drawn with the particle's texture as an additive glow (its picture
from the library's thumbnails, or the author's own image). Play the timeline to watch it. It is
a picture of the answers, not the game's own motion; Test in game shows that.

The cards stand at the attach point of the active armature when it has a bone or empty of
that name (the studio's monsters keep their hardpoints as empties), else at the 3D cursor.
"""
from pathlib import Path

import bpy

COLLECTION = "D3 Studio preview"


def _collection(scene):
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION)
        scene.collection.children.link(coll)
    for obj in list(coll.objects):
        data = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
    return coll


def _material(image):
    mat = bpy.data.materials.get("D3 Studio preview card") or bpy.data.materials.new("D3 Studio preview card")
    mat.use_nodes = True
    if hasattr(mat, "surface_render_method"):
        mat.surface_render_method = "BLENDED"
    elif hasattr(mat, "blend_method"):
        mat.blend_method = "BLEND"
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    add = nt.nodes.new("ShaderNodeAddShader")
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    glow = nt.nodes.new("ShaderNodeEmission")
    info = nt.nodes.new("ShaderNodeObjectInfo")
    # The game multiplies the texture by the particle's colour, so the glow does too (a blue on
    # a yellow texture shows green here as in game); the texture's brightness times its alpha
    # gives the glow its shape, so the dark parts of the card vanish.
    if image is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = image
        tint = nt.nodes.new("ShaderNodeMix")
        tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
        tint.inputs[0].default_value = 1.0
        nt.links.new(info.outputs["Color"], tint.inputs[6])
        nt.links.new(tex.outputs["Color"], tint.inputs[7])
        nt.links.new(tint.outputs[2], glow.inputs["Color"])
        grey = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(tex.outputs["Color"], grey.inputs[0])
        shape = nt.nodes.new("ShaderNodeMath")
        shape.operation = "MULTIPLY"
        nt.links.new(grey.outputs[0], shape.inputs[0])
        nt.links.new(tex.outputs["Alpha"], shape.inputs[1])
        floor = nt.nodes.new("ShaderNodeMapRange")    # the thumbnail's dark ground drops out
        floor.inputs["From Min"].default_value = 0.2
        nt.links.new(shape.outputs[0], floor.inputs["Value"])
        level = floor.outputs["Result"]
    else:
        nt.links.new(info.outputs["Color"], glow.inputs["Color"])
        level = None
    # A round, soft edge: 1 at the card's middle, 0 at its rim.
    uv = nt.nodes.new("ShaderNodeTexCoord")
    centre = nt.nodes.new("ShaderNodeVectorMath")
    centre.operation = "DISTANCE"
    centre.inputs[1].default_value = (0.5, 0.5, 0.0)
    nt.links.new(uv.outputs["UV"], centre.inputs[0])
    rim = nt.nodes.new("ShaderNodeMapRange")
    rim.inputs["From Min"].default_value, rim.inputs["From Max"].default_value = 0.5, 0.0
    nt.links.new(centre.outputs["Value"], rim.inputs["Value"])
    strength = nt.nodes.new("ShaderNodeMath")
    strength.operation = "MULTIPLY"
    nt.links.new(rim.outputs["Result"], strength.inputs[0])
    if level is not None:
        nt.links.new(level, strength.inputs[1])
    else:
        strength.inputs[1].default_value = 1.0
    gain = nt.nodes.new("ShaderNodeMath")
    gain.operation = "MULTIPLY"
    gain.inputs[1].default_value = 1.5
    nt.links.new(strength.outputs[0], gain.inputs[0])
    nt.links.new(gain.outputs[0], glow.inputs["Strength"])
    nt.links.new(clear.outputs[0], add.inputs[0])
    nt.links.new(glow.outputs[0], add.inputs[1])
    nt.links.new(add.outputs[0], out.inputs["Surface"])
    return mat


def _origin(context, hardpoint):
    rig = context.active_object
    if rig is not None and rig.type == "ARMATURE":
        for child in rig.children:
            if child.name.endswith(hardpoint) or child.get("d3_hardpoint") == hardpoint:
                return child.matrix_world.translation.copy()
        bone = rig.pose.bones.get(hardpoint)
        if bone is not None:
            return (rig.matrix_world @ bone.head).copy()
    return context.scene.cursor.location.copy()


def build(context, spec, image=None, image_path=None):
    """Makes the preview from a writer's preview() spec; returns how many cards it made."""
    scene = context.scene
    if image is None and image_path:
        image = bpy.data.images.load(str(Path(image_path)), check_existing=True)
    coll = _collection(scene)
    mat = _material(image)
    origin = _origin(context, spec.get("hardpoint", ""))
    fps = int(spec.get("fps", 30))
    mesh = bpy.data.meshes.new("D3 Studio preview card")
    h = 0.5
    mesh.from_pydata([(-h, 0, -h), (h, 0, -h), (h, 0, h), (-h, 0, h)], [], [(0, 1, 2, 3)])
    mesh.uv_layers.new().data.foreach_set("uv", (0, 0, 1, 0, 1, 1, 0, 1))
    mesh.materials.append(mat)
    camera = scene.camera
    end = 1
    for i, p in enumerate(spec["particles"]):
        obj = bpy.data.objects.new(f"particle {i:03d}", mesh)
        coll.objects.link(obj)
        if camera is not None:
            c = obj.constraints.new("TRACK_TO")
            c.target, c.track_axis, c.up_axis = camera, "TRACK_NEGATIVE_Y", "UP_Z"
        born = p["born"] + 1
        for frame, (pos, size, colour) in enumerate(zip(p["pos"], p["size"], p["colour"]), start=born):
            obj.location = (origin.x + pos[0], origin.y + pos[1], origin.z + pos[2])
            obj.scale = (max(size, 1e-3),) * 3
            obj.color = (*colour, 1.0)
            for path in ("location", "scale", "color"):
                obj.keyframe_insert(path, frame=frame)
        for frame, hidden in ((1, True), (born, False), (born + len(p["pos"]), True)):
            obj.hide_viewport = obj.hide_render = hidden
            obj.keyframe_insert("hide_viewport", frame=frame)
            obj.keyframe_insert("hide_render", frame=frame)
        end = max(end, born + len(p["pos"]))
    scene.render.fps = fps
    scene.frame_start, scene.frame_end = 1, max(end, 2)
    scene.frame_set(1)
    return len(spec["particles"])
