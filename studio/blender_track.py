"""Blender 5.x: export one non-root pose translation track for animation.py.

Use a stock reference rig and an independently editable copy imported from the
same Asset Studio GLB. Move the pose bone (not its rest transform), and leave
both armature objects' orientation and scale unchanged. Object position is
ignored. This exports only the selected bone's location, not other edits.
"""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import animation as ani
from export_glb import appearance, matrix, sample


TOLERANCE = 0.002


def rows(prs):
    cols = matrix(prs)
    return Matrix([cols[i::4] for i in range(4)])


def distance(a, b):
    return max(abs(x-y) for r, s in zip(a,b) for x,y in zip(r,s))


def rig_bind(rig, hashes, inverses):
    if rig is None or rig.type != "ARMATURE" or not rig.animation_data:
        raise ValueError("expected an animated armature in the scene")
    conversion = rig.matrix_world.to_3x3().to_4x4()
    if distance(conversion.transposed() @ conversion, Matrix.Identity(4)) > TOLERANCE:
        raise ValueError("armature object must keep its original unscaled basis")
    if len(rig.pose.bones) != len(hashes):
        raise ValueError("armature bone count differs from source")
    result = []
    for h, inv in zip(hashes, inverses):
        bone = rig.pose.bones.get(f"Bone_{h:08x}")
        if bone is None:
            raise ValueError("armature bone names differ from source")
        corrected = rows(inv) @ conversion @ bone.bone.matrix_local
        if corrected.translation.length > TOLERANCE:
            raise ValueError("armature rest positions or object orientation differ from source")
        result.append((bone, corrected))
    return result


def local_pose(bone):
    return bone.parent.matrix.inverted() @ bone.matrix


def track(app, clip, permutation_index, bone_hash, reference, edited):
    hashes, parents, _, inverses, _ = appearance(app, 0)
    if bone_hash not in hashes:
        raise ValueError("bone hash not in appearance")
    slot = hashes.index(bone_hash)
    parent = parents[slot]
    if parent < 0:
        raise ValueError("this exporter handles non-root bones only")
    info, _, _ = ani.describe(clip, permutation_index)
    if {int(b["hash"], 16) for b in info["bones"]} != set(hashes):
        raise ValueError("clip bone set differs from appearance")
    idx = next(b["index"] for b in info["bones"] if int(b["hash"], 16) == bone_hash)
    doc = ani.track_document(clip, permutation_index, idx)
    frame_count = doc["frame_count"]
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    if not math.isclose(fps, doc["frames_per_second"], abs_tol=0.001) or not 2 <= frame_count <= 4096:
        raise ValueError("Blender timeline must match a supported native clip rate and length")
    if scene.frame_end - scene.frame_start + 1 != frame_count:
        raise ValueError("scene frame range must equal the clip's frame count")
    base = rig_bind(reference, hashes, inverses)
    edit = rig_bind(edited, hashes, inverses)
    for i, ((a, c), (b, d)) in enumerate(zip(base, edit)):
        expected = None if parents[i] < 0 else f"Bone_{hashes[parents[i]]:08x}"
        if any((x.parent.name if x.parent else None) != expected for x in (a,b)):
            raise ValueError("armature hierarchy differs from native rig")
        if distance(c, d) > TOLERANCE:
            raise ValueError("reference and edited rigs have different rest bases")
    before, child = base[slot]
    after, _ = edit[slot]
    parent_c = base[parent][1]
    child_inv = child.inverted()
    keys, values = doc["frames"], doc["xyz"]
    positions = []
    peak = 0.
    initial, subframe = scene.frame_current, scene.frame_subframe
    try:
        for i in range(frame_count):
            scene.frame_set(scene.frame_start + i)
            stock = parent_c @ local_pose(before) @ child_inv
            changed = parent_c @ local_pose(after) @ child_inv
            expected = Vector(sample(keys, values, i))
            if (stock.translation-expected).length > TOLERANCE:
                raise ValueError(f"stock Blender action does not match the native key at frame {i}")
            if distance(stock.to_3x3(), changed.to_3x3()) > TOLERANCE:
                raise ValueError(f"rotation or scale changed on the selected bone at frame {i}")
            delta = changed.translation-stock.translation
            if not all(map(math.isfinite, delta)):
                raise ValueError("non-finite pose edit")
            peak = max(peak, delta.length)
            positions.append(list(expected+delta))
    finally:
        scene.frame_set(initial, subframe=subframe)
    if peak <= TOLERANCE:
        raise ValueError("selected bone has no measurable location edit")
    doc.update(frames=list(range(frame_count)), xyz=positions)
    # Validate the document through the same write-back path before publishing it.
    ani.import_track(clip, permutation_index, idx, doc)
    return doc, peak


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("appearance", type=Path)
    p.add_argument("clip", type=Path)
    p.add_argument("--bone-hash", required=True, type=lambda x: int(x, 16))
    p.add_argument("--reference", required=True)
    p.add_argument("--edited", required=True)
    p.add_argument("--permutation", type=int, default=0)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(sys.argv[sys.argv.index("--")+1:])
    if any(f.stat().st_size > ani.MAX_ASSET for f in (args.appearance, args.clip)):
        p.error("input exceeds asset size limit")
    doc, peak = track(args.appearance.read_bytes(), args.clip.read_bytes(),
                      args.permutation, args.bone_hash, bpy.data.objects.get(args.reference),
                      bpy.data.objects.get(args.edited))
    with args.out.open("x") as f:
        json.dump(doc, f, allow_nan=False)
        f.write("\n")
    print(f"Exported native bone index {doc['bone']}, peak movement {peak:.5f}")


if __name__ == "__main__":
    main()
