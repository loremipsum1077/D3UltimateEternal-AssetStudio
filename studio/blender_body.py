"""Bring a body, rig and clips out of the Blender scene, for any wizard that needs them.

export_body() writes the folder the studio's writers read (wizard/monster.py load_body):

    mesh.json    every mesh skinned to the armature: corners, normals, UVs, one to three weights
    rig.json     the armature's joints (rest pose) and each clip sampled frame by frame
    atlas.rgba   the colour atlas's pixels, if one is chosen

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


class SceneAdapter:
    """The Blender scene, as the wizard's Context asks about it."""

    KINDS = {"object": "objects", "action": "actions", "image": "images"}

    def __init__(self, scene):
        self.scene = scene

    def has(self, kind, name):
        return name in getattr(bpy.data, self.KINDS[kind])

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
