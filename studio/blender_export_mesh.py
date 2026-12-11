"""Write authored skinned mesh corners from a saved Blender scene.

Use Blender --background file.blend --python blender_export_mesh.py -- new.json.
Only meshes with the AssetStudio export property are exported. Vertex groups
must use the selected reference rig's bone names. Export is of the editable
rest mesh, not the pose or a modifier-evaluated mesh.
"""
import json
from pathlib import Path
import sys

import bpy

EXPORT_TAG = "AssetStudio export"


def write_mesh(rig, objects, path):
    bones=[b.name for b in rig.data.bones]
    joint={name:i for i,name in enumerate(bones)}
    rows=[]; triangles=[]; seen={}
    for ob in objects:
        if ob.find_armature()!=rig or not ob.data.uv_layers:
            raise ValueError("export mesh needs the reference armature and a UV map")
        m=ob.data
        m.calc_loop_triangles()
        transform=ob.matrix_world
        ntransform=transform.to_3x3().inverted().transposed()
        backwards=transform.to_3x3().determinant()<0
        for tri in m.loop_triangles:
            q=[]
            for i in tri.loops:
                vertex=m.vertices[m.loops[i].vertex_index]
                pairs=tuple(sorted((joint[ob.vertex_groups[g.group].name],round(g.weight,7))
                                    for g in vertex.groups if g.weight>0))
                normal=(ntransform @ m.corner_normals[i].vector).normalized()
                norm=tuple(round(x,7) for x in normal)
                uv=tuple(round(x,7) for x in m.uv_layers[0].data[i].uv)
                row=tuple(round(x,7) for x in transform @ vertex.co),norm,uv,pairs
                if row not in seen:
                    seen[row]=len(rows); rows.append(row)
                q.append(seen[row])
            if len(set(q))!=3:
                raise ValueError("degenerate authored triangle")
            triangles.append(q if not backwards else q[::-1])
    if not triangles:
        raise ValueError("no marked mesh triangles")
    with path.open("x") as stream:
        json.dump({"bones":bones,"vertices":rows,"triangles":triangles},stream)
    return len(rows),len(triangles)


if __name__ == "__main__":
    out,=map(Path,sys.argv[sys.argv.index("--")+1:])
    parts=sorted((ob for ob in bpy.context.scene.objects if ob.type=="MESH" and ob.get(EXPORT_TAG)),
                 key=lambda ob:int(ob[EXPORT_TAG]))
    if not parts:
        raise ValueError("no editable meshes marked for export")
    rig=parts[0].find_armature()
    if rig is None:
        raise ValueError("no reference rig on the marked mesh")
    print("AUTHORED",*write_mesh(rig,parts,out))
