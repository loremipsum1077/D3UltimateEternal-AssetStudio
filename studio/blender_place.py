"""The Place shelf's tools in Blender: a top-down layout of the game's tiles, markers and props.

A layout is an empty (the root) with everything of the place as its children, in game units
seen from above (Blender's x and y are the zone file's; 1 is about a foot):

    tile.<scene>    a tile's footprint: its walkable ground as flat faces, at its corner, with
                    the scene's name in the custom property d3_scene (Add tile, Import layout)
    start, waypoint, boss, exit.<to>
                    empties with d3_marker (and d3_to for a way out: town, hideout or a zone's
                    file name); the empty's turn about z is the angle
    any other mesh  a prop of the user's own: its mesh is the prop's kind (objects that share a
                    mesh are the same prop), its turn about z and its scale go in the zone, and
                    the first image of its material is its colour atlas

export_layout() writes what the Place wizard reads (wizard/place.py load_body): layout.json and,
for each kind of prop, props/<kind>.json (the mesh, in its own units) and props/<kind>.rgba.
Only names and positions of the game's tiles leave Blender; their footprints are drawn from the
user's own library each time and stay in the .blend.
"""
import json
import math
import re
from pathlib import Path

import bpy

TILE, MARKER, TO, FILL, LIT = "d3_scene", "d3_marker", "d3_to", "d3_fill", "d3_lit"
ORDER = "d3_order"          # tiles keep the order they were added in (the zone file's)
KINDS = ("start", "waypoint", "boss", "exit")
SNAP = 10.0


def is_tile(obj):
    return obj.get(TILE) is not None


def is_marker(obj):
    return obj.type == "EMPTY" and obj.get(MARKER) in KINDS


def is_prop(obj):
    return obj.type == "MESH" and not is_tile(obj)


def root_of(context):
    """The layout under the active object (itself or a parent), or the only one in the file."""
    obj = context.active_object
    while obj is not None:
        if obj.get("d3_layout"):
            return obj
        obj = obj.parent
    roots = [o for o in bpy.data.objects if o.get("d3_layout")]
    return roots[0] if len(roots) == 1 else None


def new_layout(context, name="D3 Place"):
    root = bpy.data.objects.new(name, None)
    root.empty_display_type = "PLAIN_AXES"
    root.empty_display_size = 20
    root["d3_layout"] = 1
    context.scene.collection.objects.link(root)
    return root


def _link(context, root, obj):
    (root.users_collection[0] if root.users_collection else context.scene.collection).objects.link(obj)
    obj.parent = root


def add_marker(context, root, kind, x, y, angle=0.0, to=None):
    if kind not in KINDS:
        raise ValueError(f"a marker is one of {', '.join(KINDS)}")
    name = f"exit.{to or 'town'}" if kind == "exit" else kind
    obj = bpy.data.objects.new(name, None)
    obj.empty_display_type = {"start": "SINGLE_ARROW", "waypoint": "CIRCLE", "boss": "CONE",
                              "exit": "ARROWS"}[kind]
    obj.empty_display_size = 6
    obj[MARKER] = kind
    if kind == "exit":
        obj[TO] = to or "town"
    obj.location = (x, y, 0)
    obj.rotation_euler = (0, 0, math.radians(angle))
    _link(context, root, obj)
    return obj


def tile_faces(scene):
    """The walkable cells of a scene (its sno_json tree) as quads: (vertices, faces)."""
    verts, faces = [], []
    for c in scene["tNavZoneDef"]["arNavCells"]:
        if not c["uFlags"] & 1:
            continue
        (x0, y0, _), (x1, y1, z) = c["tMin"], c["tMax"]
        n = len(verts)
        verts += [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
        faces.append((n, n + 1, n + 2, n + 3))
    return verts, faces


def add_tile(context, root, gamedata, name, x, y, fill=False):
    """A tile's footprint from the user's own library, its corner at (x, y) snapped to 10 feet."""
    import navzone
    scene = gamedata.doc("Scene", name)["data"]
    mesh = bpy.data.meshes.get(f"tile.{name}")
    if mesh is None:
        verts, faces = tile_faces(scene)
        w, h = navzone.size(scene)
        n = len(verts)
        verts += [(0, 0, 0), (w, 0, 0), (w, h, 0), (0, h, 0)]
        edges = [(n, n + 1), (n + 1, n + 2), (n + 2, n + 3), (n + 3, n)]
        mesh = bpy.data.meshes.new(f"tile.{name}")
        mesh.from_pydata(verts, edges, faces)
        mesh.update()
    obj = bpy.data.objects.new(f"tile.{name}", mesh)
    obj[TILE] = name
    obj[ORDER] = sum(1 for o in root.children_recursive if is_tile(o))
    if fill:
        obj[FILL] = 1
    obj.location = (round(x / SNAP) * SNAP, round(y / SNAP) * SNAP, 0)
    obj.display_type = "WIRE" if fill else "SOLID"
    _link(context, root, obj)
    return obj


def import_layout(context, root, gamedata, text):
    """A zone or layout file's tiles and markers under `root`; returns how many tiles."""
    import zone_file
    layout = zone_file.read(text)
    for s in layout["scenes"]:
        add_tile(context, root, gamedata, s["name"], s["x"], s["y"], s.get("fill", False))
    for p in layout["placed"]:
        if p["kind"] == "place" and p["actor"] == "Waypoint":
            add_marker(context, root, "waypoint", p["x"], p["y"], p["angle"])
        elif p["kind"] in ("start", "boss", "exit"):
            add_marker(context, root, p["kind"], p["x"], p["y"], p["angle"], p.get("to"))
    return len(layout["scenes"])


def _angle(obj):
    return round(math.degrees(obj.matrix_world.to_euler().z) % 360, 2)


def prop_kind(obj):
    return re.sub(r"[^A-Za-z0-9_]+", "_", obj.data.name).strip("_")[:24] or "prop"


def prop_mesh(obj):
    """A prop's mesh in its own units (the object's scale goes in the zone), as
    blender_export_mesh writes corners: [[xyz, normal, uv, weights]], triangles."""
    m = obj.data
    m.calc_loop_triangles()
    uv = m.uv_layers.active.data if m.uv_layers else None
    rows, seen, tris = [], {}, []
    for tri in m.loop_triangles:
        q = []
        for i in tri.loops:
            v = m.vertices[m.loops[i].vertex_index].co
            n = m.corner_normals[i].vector
            t = uv[i].uv if uv is not None else (0.5, 0.5)
            row = ((round(v.x, 5), round(v.y, 5), round(v.z, 5)), (round(n.x, 5), round(n.y, 5), round(n.z, 5)),
                   (round(min(1, max(0, t[0])), 5), round(min(1, max(0, t[1])), 5)))
            if row not in seen:
                seen[row] = len(rows)
                rows.append(row)
            q.append(seen[row])
        if len(set(q)) == 3:
            tris.append(q)
    return {"bones": ["root"], "vertices": [[list(p), list(n), list(t), [[0, 1.0]]] for p, n, t in rows],
            "triangles": tris}


def prop_atlas(obj):
    """The first image of the prop's material, as a square RGBA picture of 32 to 512 pixels."""
    for slot in obj.material_slots:
        mat = slot.material
        if mat is None or mat.node_tree is None:
            continue
        for node in mat.node_tree.nodes:
            image = getattr(node, "image", None)
            if image is not None:
                w, h = image.size
                if w != h or w not in (32, 64, 128, 256, 512):
                    raise ValueError(f"{obj.name}: its picture {image.name} is {w}x{h}; use a square "
                                     "of 32 to 512 pixels")
                from blender_body import image_rgba
                return image_rgba(image).tobytes()
    return None


def layout_of(root):
    """The layout under `root` as zone_file's dict, and {prop kind: an object of it}."""
    layout = {"scenes": [], "placed": []}
    kinds = {}
    for obj in sorted(root.children_recursive, key=lambda o: (o.get(ORDER, 1 << 30), o.name)):
        x, y = obj.matrix_world.translation.x, obj.matrix_world.translation.y
        if is_tile(obj):
            tile = {"name": obj[TILE], "x": round(x, 2), "y": round(y, 2)}
            if obj.get(FILL):
                tile["fill"] = True
            if obj.get(LIT):
                tile["lit"] = True
            layout["scenes"].append(tile)
        elif is_marker(obj):
            p = {"kind": obj[MARKER], "x": round(x, 2), "y": round(y, 2), "angle": _angle(obj)}
            if obj[MARKER] == "exit":
                p["to"] = str(obj.get(TO) or "town")
            if obj[MARKER] == "boss" and obj.get("d3_actor"):
                p["actor"] = str(obj["d3_actor"])
            layout["placed"].append(p)
        elif is_prop(obj):
            kind = prop_kind(obj)
            if kind not in kinds:
                kinds[kind] = obj
            s = obj.matrix_world.to_scale()
            if max(s) - min(s) > 1e-3:
                raise ValueError(f"{obj.name}: scale a prop the same way in x, y and z")
            layout["placed"].append({"kind": "prop", "prop": kind, "x": round(x, 2), "y": round(y, 2),
                                     "angle": _angle(obj), "scale": round(sum(s) / 3, 4)})
    return layout, kinds


def export_layout(root, out):
    """Writes layout.json and the props' meshes and atlases into `out` (it exists)."""
    out = Path(out)
    layout, kinds = layout_of(root)
    if not layout["scenes"]:
        raise ValueError(f"{root.name}: the layout has no tiles (Add tile, or Import layout)")
    (out / "layout.json").write_text(json.dumps(layout, indent=1))
    if kinds:
        (out / "props").mkdir()
    for kind, obj in kinds.items():
        (out / "props" / f"{kind}.json").write_text(json.dumps(prop_mesh(obj), allow_nan=False))
        atlas = prop_atlas(obj)
        if atlas is not None:
            (out / "props" / f"{kind}.rgba").write_bytes(atlas)
    return ["layout.json"] + [f"props/{k}.json" for k in kinds]
