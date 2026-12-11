"""Bring a body, rig and clips out of the Blender scene, for any wizard that needs them.

export_body() writes the folder the studio's writers read (wizard/monster.py load_body):

    mesh.json    every mesh skinned to the armature: corners, normals, UVs, one to three weights
    rig.json     the armature's joints (rest pose) and each clip sampled frame by frame
    atlas.rgba   the colour atlas's pixels, if one is chosen

export_scene() writes what a shelf's SCENE declaration names (wizard/look.py SCENE):

    <key>.png    each picture field's image, as 8-bit RGBA
    <key>.ogg    for a sound field (a file path): the sound as Ogg Vorbis
    <key>.json   for an action field: the action on the armature it animates, sampled at
                 the clip's frame rate, each bone's world matrix (clip_writer.py)
    meshes.json  for a mesh field: every mesh of the same Appearance that Export to Blender
                 brought in (Appearance_<sno>_<subobject>), its vertices in game units, in order
    layout.json, props/<kind>.json and .rgba
                 for a layout field: the Place tools' layout (blender_place.export_layout)

SceneAdapter answers the wizard's questions about the scene (wizard/context.py).
"""
from array import array
import json
from pathlib import Path

import bpy
from mathutils import Matrix

from blender_export_mesh import write_mesh


def prs(matrix):
    t, q, s = matrix.decompose()
    if max(s) - min(s) > .0001 or min(s) <= 0:
        raise ValueError("Only positive uniform bone scale is supported")
    return [q.x, q.y, q.z, q.w, *t, sum(s) / 3]


def local(pose, name):
    m = getattr(pose, name)
    return getattr(pose.parent, name).inverted() @ m if pose.parent else m


def sample(scene, rig, action, last, fps, name, contact=None):
    """An action's pose, bone by bone, for frames 1 to `last`."""
    if last < 2 or last >= 256:
        raise ValueError(f"{name}: clips are 2 to 255 frames, starting at frame 1")
    if not action or len(action.slots) != 1 or action.slots[0].target_id_type != "OBJECT":
        raise ValueError(f"{name}: pick a saved action with one armature slot")
    if contact is not None and not 1 < contact < last:
        raise ValueError(f"{name}: the contact frame must be inside the clip")
    data = rig.animation_data_create()
    old, slot, frame, blend = data.action, data.action_slot, scene.frame_current, data.use_nla
    old_subframe = scene.frame_subframe
    basis = [b.matrix_basis.copy() for b in rig.pose.bones]
    result = []
    try:
        data.use_nla = False
        data.action = None
        for b in rig.pose.bones:
            b.matrix_basis = Matrix.Identity(4)
        data.action = action
        data.action_slot = action.slots[0]
        for f in range(1, last + 1):
            scene.frame_set(f)
            result.append([prs(local(b, "matrix")) for b in rig.pose.bones])
    finally:
        data.action = old
        if slot and old:
            data.action_slot = slot
        data.use_nla = blend
        for b, m in zip(rig.pose.bones, basis):
            b.matrix_basis = m
        scene.frame_set(frame, subframe=old_subframe)
    doc = {"name": name, "fps": fps, "poses": result}
    if contact is not None:
        doc["contact"] = contact - 1
    return doc


def action_rig(action):
    """The armature an action animates: the one using it, else the one whose bones its
    curves name (an imported clip waits in the file unused)."""
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    for o in arms:
        if o.animation_data and o.animation_data.action == action:
            return o
    names = set()
    for fc in _curves(action):
        if fc.data_path.startswith('pose.bones["'):
            names.add(fc.data_path.split('"')[1])
    best = max(arms, key=lambda o: len(names & set(o.pose.bones.keys())), default=None)
    if best is None or not names & set(best.pose.bones.keys()):
        raise ValueError(f"no armature in the scene has the bones action {action.name!r} moves")
    return best


def _curves(action):
    curves = list(getattr(action, "fcurves", []) or [])
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                curves.extend(bag.fcurves)
    return curves


def sample_world(scene, action, fps):
    """An action sampled at `fps` over its frame range: every bone's world matrix at rest and
    at each sample (16 floats, rows), for clip_writer.poses()."""
    rig = action_rig(action)
    start, end = action.frame_range
    step = scene.render.fps / scene.render.fps_base / fps
    count = int(round((end - start) / step)) + 1
    if not 2 <= count <= 255:
        raise ValueError(f"{action.name}: {count} frames at {fps} a second; a clip has 2 to 255")
    data = rig.animation_data_create()
    old, slot, frame, blend = data.action, data.action_slot, scene.frame_current, data.use_nla
    old_subframe = scene.frame_subframe
    basis = [b.matrix_basis.copy() for b in rig.pose.bones]
    flat = lambda m: [v for row in m for v in row]
    world = rig.matrix_world
    rest = [flat(world @ b.bone.matrix_local) for b in rig.pose.bones]
    frames = []
    try:
        data.use_nla = False
        data.action = action
        if len(action.slots):
            data.action_slot = action.slots[0]
        for k in range(count):
            f = start + k * step
            scene.frame_set(int(f), subframe=f - int(f))
            frames.append([flat(world @ b.matrix) for b in rig.pose.bones])
    finally:
        data.action = old
        if slot and old:
            data.action_slot = slot
        data.use_nla = blend
        for b, m in zip(rig.pose.bones, basis):
            b.matrix_basis = m
        scene.frame_set(frame, subframe=old_subframe)
    return {"action": action.name, "fps": fps, "bones": [b.name for b in rig.pose.bones],
            "rest": rest, "frames": frames}


def ogg_vorbis(path):
    """A sound file as Ogg Vorbis at 44100 Hz, written by Blender's own audio library (aud),
    which has a Vorbis encoder whatever FFmpeg the system has."""
    import tempfile
    import aud
    sound = aud.Sound(str(path))
    specs = sound.specs
    channels = 1 if specs[1] == 1 else 2
    sound = sound.resample(44100, False)
    if specs[1] > 2:
        sound = sound.rechannel(2)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "sound.ogg"
        sound.write(str(out), rate=44100, channels=channels, format=aud.FORMAT_S16,
                    container=aud.CONTAINER_OGG, codec=aud.CODEC_VORBIS, bitrate=160000)
        return out.read_bytes()


def skinned(scene, rig):
    return sorted((o for o in scene.objects if o.type == "MESH" and o.find_armature() == rig),
                  key=lambda o: o.name)


def check_rig(scene, rig):
    if not rig or rig.type != "ARMATURE":
        raise ValueError("Pick the armature that skins the body")
    if any(abs(a - b) > .0001 for r, q in zip(rig.matrix_world, Matrix.Identity(4)) for a, b in zip(r, q)):
        raise ValueError("Apply the armature's object transforms first")
    parts = skinned(scene, rig)
    if not parts:
        raise ValueError("No mesh is skinned to that armature")
    for o in parts:
        if not o.data.uv_layers:
            raise ValueError(f"{o.name}: add a UV map for the colour atlas")
        if {g.name for g in o.vertex_groups} - set(rig.data.bones.keys()):
            raise ValueError(f"{o.name}: remove vertex groups that do not name rig bones")
    if scene.render.fps_base != 1 or not 1 <= scene.render.fps <= 60:
        raise ValueError("Use a whole scene frame rate from 1 to 60")
    return parts


def atlas_pixels(image):
    w, h = image.size
    if w != h or w not in (32, 64, 128, 256, 512) or image.channels != 4:
        raise ValueError("Choose a square RGBA atlas: 32, 64, 128, 256 or 512 pixels")
    pixels = array("f", [0.0]) * (w * h * 4)
    image.pixels.foreach_get(pixels)
    linear = image.is_float and image.colorspace_settings.name != "Non-Color"

    def encode(value, i):
        v = max(0., min(1., value))
        if linear and i % 4 != 3:
            v = 12.92 * v if v <= .0031308 else 1.055 * pow(v, 1 / 2.4) - .055
        return round(255 * v)
    return w, bytes(encode(v, i) for i, v in enumerate(pixels))


def export_body(scene, rig, clips, atlas, out):
    """clips: {kind: (action, last frame, contact frame or None)}; writes `out` (a new folder)."""
    parts = check_rig(scene, rig)
    fps = scene.render.fps
    doc = {"joints": [{"name": b.name, "parent": b.parent.name if b.parent else None,
                       "rest": prs(local(b, "matrix_local"))} for b in rig.data.bones]}
    for kind, (action, last, contact) in clips.items():
        if action is not None:
            doc[kind] = sample(scene, rig, action, last, fps, kind.title(), contact)
    out = Path(out)
    out.mkdir(parents=True)
    counts = write_mesh(rig, parts, out / "mesh.json")
    (out / "rig.json").write_text(json.dumps(doc, allow_nan=False))
    if atlas is not None:
        size, rgba = atlas_pixels(atlas)
        (out / "atlas.rgba").write_bytes(rgba)
    return counts


def export_for(body, values, scene, out):
    """Exports what a shelf's BODY declaration names (wizard/monster.py BODY) from `values`."""
    rig = bpy.data.objects.get(values.get(body["rig"]) or "")
    if rig is None:
        raise ValueError(f"{body['rig']}: pick the armature")
    atlas = bpy.data.images.get(values.get(body.get("atlas")) or "") if body.get("atlas") else None
    clips = {}
    for kind, (action_key, end_key, contact_key) in body["clips"].items():
        action = bpy.data.actions.get(values.get(action_key) or "")
        if action is None:
            continue
        last = values.get(end_key) or int(round(action.frame_range[1]))
        contact = values.get(contact_key) if contact_key else None
        clips[kind] = (action, int(last), int(contact) if contact else None)
    return export_body(scene, rig, clips, atlas, out)


def image_rgba(image):
    """A Blender image as (height, width, 4) 8-bit RGBA, top row first (sRGB, as painted)."""
    import numpy as np
    w, h = image.size
    if not w or not h:
        raise ValueError(f"{image.name}: the image has no pixels (is its file missing?)")
    pixels = np.empty(w * h * 4, np.float32)
    image.pixels.foreach_get(pixels)
    px = pixels.reshape(h, w, 4)[::-1].copy()
    if image.channels == 3:
        px[..., 3] = 1.0
    if image.is_float and image.colorspace_settings.name != "Non-Color":
        rgb = np.clip(px[..., :3], 0, 1)
        px[..., :3] = np.where(rgb <= .0031308, 12.92 * rgb, 1.055 * np.power(rgb, 1 / 2.4) - .055)
    return np.clip(np.round(px * 255), 0, 255).astype(np.uint8)


APPEARANCE_MESH = r"^Appearance_(\d+)_(\d+)(\.\d+)?$"


def appearance_meshes(obj):
    """{subobject: object} of every mesh in the file from the same Appearance as `obj` (by the
    names Export to Blender gives them), or ValueError."""
    import re
    m = re.match(APPEARANCE_MESH, obj.name) if obj is not None else None
    if obj is None or obj.type != "MESH" or not m:
        raise ValueError("pick a mesh that Export to Blender brought in (Appearance_<sno>_<n>)")
    out = {}
    for o in bpy.data.objects:
        n = re.match(APPEARANCE_MESH, o.name)
        if o.type == "MESH" and n and n.group(1) == m.group(1):
            if int(n.group(2)) in out:
                raise ValueError(f"two meshes for subobject {n.group(2)}: keep one {o.name}")
            out[int(n.group(2))] = o
    return out


def mesh_positions(obj):
    """The mesh's vertices (as Edit or Sculpt mode leave them) in game units: Blender's glTF
    import turned the game's (x, y, z) into (x, -z, y)."""
    if obj.mode != "OBJECT":
        obj.update_from_editmode()
    return [[v.co.x, v.co.z, -v.co.y] for v in obj.data.vertices]


def export_scene(spec, values, scene, out):
    """Exports a shelf's SCENE declaration: pictures and edited meshes. Returns what it wrote."""
    import texture_writer
    out = Path(out)
    out.mkdir(parents=True)
    wrote = []
    for key in spec.get("images", ()):
        name = values.get(key)
        if not name:
            continue
        image = bpy.data.images.get(name)
        if image is None:
            raise ValueError(f"{key}: no image named {name!r}")
        (out / f"{key}.png").write_bytes(texture_writer.write_png(image_rgba(image)))
        wrote.append(f"{key}.png")
    meshes = {}
    for key in spec.get("meshes", ()):
        name = values.get(key)
        if not name:
            continue
        for sub, obj in appearance_meshes(bpy.data.objects.get(name)).items():
            meshes[str(sub)] = mesh_positions(obj)
    if meshes:
        (out / "meshes.json").write_text(json.dumps(meshes, allow_nan=False))
        wrote.append("meshes.json")
    for key in spec.get("sounds", ()):
        path = values.get(key)
        if not path:
            continue
        (out / f"{key}.ogg").write_bytes(ogg_vorbis(bpy.path.abspath(path)))
        wrote.append(f"{key}.ogg")
    for key, rate_key in spec.get("actions", ()):
        name = values.get(key)
        if not name:
            continue
        action = bpy.data.actions.get(name)
        if action is None:
            raise ValueError(f"{key}: no action named {name!r}")
        fps = float(values.get(rate_key) or 30)
        (out / f"{key}.json").write_text(json.dumps(sample_world(scene, action, fps), allow_nan=False))
        wrote.append(f"{key}.json")
    for key in spec.get("layouts", ()):
        name = values.get(key)
        if not name:
            continue
        root = bpy.data.objects.get(name)
        if root is None or not root.get("d3_layout"):
            raise ValueError(f"{key}: {name!r} is not a layout the Place tools made")
        import blender_place
        wrote += blender_place.export_layout(root, out)
    return wrote


class SceneAdapter:
    """The Blender scene, as the wizard's Context asks about it."""

    KINDS = {"object": "objects", "action": "actions", "image": "images"}

    def __init__(self, scene):
        self.scene = scene

    def has(self, kind, name):
        return name in getattr(bpy.data, self.KINDS[kind])

    def image_size(self, name):
        image = bpy.data.images.get(name or "")
        return tuple(image.size) if image is not None else None

    def action_end(self, name):
        action = bpy.data.actions.get(name or "")
        if not action:
            return None
        return int(round(action.frame_range[1]))

    def marker_frame(self, word):
        for m in self.scene.timeline_markers:
            if word.lower() in m.name.lower():
                return m.frame
        return None

    def body_issues(self, values):
        from wizard.model import Issue
        rig = bpy.data.objects.get(values.get("rig") or "")
        try:
            parts = check_rig(self.scene, rig)
        except ValueError as err:
            return [Issue(str(err), "rig")]
        issues = []
        if not 1 <= len(rig.data.bones) <= 34:
            issues.append(Issue(f"the rig has {len(rig.data.bones)} bones; the studio writes 1 to 34", "rig"))
        image = bpy.data.images.get(values.get("atlas") or "")
        if image is not None:
            w, h = image.size
            if w != h or w not in (32, 64, 128, 256, 512):
                issues.append(Issue("use a square image of 32 to 512 pixels", "atlas"))
        if not any(len(p.data.polygons) for p in parts):
            issues.append(Issue("the skinned meshes have no faces", "rig"))
        return issues
