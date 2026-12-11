"""An original mesh from Blender as a prop that stands in a place: its files under new IDs.

A prop is one mesh (any number of Blender objects joined by the export) with a colour atlas,
written on the body template the Monster wizard uses (actor_body.py) with a rig of one bone,
so it needs nothing of a stock prop's mesh:

    +0  Actor       a stock scenery actor's settings (PROP_ACTOR), on the files below
    +1  Appearance  the author's mesh, every corner on the one bone
    +2  Textures    the author's colour atlas (or a plain one)
    +3  Anim        a still clip of that bone
    +4  AnimSet     the still clip for every tag an idle prop plays

It does not stop anyone by itself: the place writer cuts its outline out of the ground of the
tile it stands on (navzone.carve), so heroes and monsters walk around it.
"""
import copy
import math

PROP_ACTOR = "a2dun_Zolt_Tablets"      # scenery (ACTORTYPE_ENVIRONMENT) with an AnimSet, no physics
FILES = 5
ROOT = {"name": "root", "parent": None, "rest": [0, 0, 0, 1, 0, 0, 0, 1]}
IDLE_TAGS = (69632, 69968, 69664)       # NEUTRAL, IDLE_NEUTRAL, IDLE_01


class _Project:
    """What actor_body and actor_rig need of a project: the first ID and a name."""

    def __init__(self, name, base):
        self.name, self.base = name, base


def rigid(mesh):
    """A mesh exported from Blender (blender_export_mesh's corners) on the one bone."""
    rows = []
    for row in mesh["vertices"]:
        xyz, normal, uv = row[0], row[1], row[2]
        u, v = uv
        rows.append([list(xyz), list(normal), [min(1, max(0, u)), min(1, max(0, v))], [[0, 1.0]]])
    return {"bones": ["root"], "vertices": rows, "triangles": [list(t) for t in mesh["triangles"]]}


def bounds(mesh):
    xyz = [r[0] for r in mesh["vertices"]]
    low = [min(p[i] for p in xyz) for i in range(3)]
    high = [max(p[i] for p in xyz) for i in range(3)]
    return low, high


def ground_points(mesh):
    """The mesh's corners seen from above: where it stands on the ground (prop units)."""
    return [(r[0][0], r[0][1]) for r in mesh["vertices"]]


def issues(mesh, atlas=None):
    """Problems with an exported prop mesh, as text."""
    out = []
    if not mesh.get("triangles"):
        out.append("the prop mesh has no faces")
    if len(mesh.get("vertices", ())) > 65535:
        out.append("a prop has at most 65535 corners")
    if mesh.get("vertices"):
        low, high = bounds(mesh)
        if max(h - l for l, h in zip(low, high)) > 200:
            out.append("the prop is over 200 feet across: scale it down in Blender")
        if high[0] - low[0] < .5 and high[1] - low[1] < .5:
            out.append("the prop has no width on the ground")
    if atlas is not None:
        size = atlas[0]
        if size not in (32, 64, 128, 256, 512):
            out.append("the prop's atlas is a square of 32 to 512 pixels")
    return out


def files(gamedata, mesh, base, stem, atlas=None):
    """[(group, sno, bytes, name)] of one prop's files. `atlas` is (size, RGBA bytes) or None."""
    import actor_body
    from actor_rig import Rig, native_clip, make_set
    from wizard.monster import TEMPLATE_APPEARANCE, TEMPLATE_TEXTURE, TEMPLATE_ACTOR
    project = _Project(stem[len("AssetStudio_"):] if stem.startswith("AssetStudio_") else stem, base)
    body = rigid(mesh)
    rig = Rig({"joints": [ROOT]}, project)
    app = actor_body.make_appearance(gamedata.read("Appearance", TEMPLATE_APPEARANCE), body, rig, project)
    size, rgba = atlas or (64, None)
    tex, _ = actor_body.make_texture(gamedata.read("Textures", TEMPLATE_TEXTURE), size,
                                     project=project, rgba=rgba)
    still = {"name": "Idle", "fps": 30, "poses": [[ROOT["rest"]], [ROOT["rest"]]]}
    clip = native_clip(base + 3, still, rig.hashes, True, base + 1)
    animset = make_set({tag: base + 3 for tag in IDLE_TAGS}, base + 4)

    doc = gamedata.doc("Actor", PROP_ACTOR)
    a = doc["data"]
    template = gamedata.doc("Actor", TEMPLATE_ACTOR)["data"]
    low, high = bounds(mesh)
    centre = [(l + h) / 2 for l, h in zip(low, high)]
    half = [(h - l) / 2 for l, h in zip(low, high)]
    radius = max(.5, math.hypot(half[0], half[1]))
    a.update(snoAppearance=base + 1, snoAnimSet=base + 4, snoAnimTree=-1, snoMonster=-1, snoPhysics=-1,
             arActorLooks=copy.deepcopy(template["arActorLooks"]))
    a["wcylBounds"] = {"wpBase": [centre[0], centre[1], low[2]], "wdHeight": high[2] - low[2], "wdRadius": radius}
    a["wsBounds"] = {"wpCenter": centre, "wdRadius": math.hypot(*half)}
    a["aabbBounds"] = {"wp": centre, "wvExt": half}
    coll = a["tCollData"]
    coll["wcylCollision"] = {"wpBase": [0.0, 0.0, 0.0], "wdHeight": max(1.0, high[2] - low[2]), "wdRadius": radius}
    actor = gamedata.write("Actor", doc, base)
    return [("Actor", base, actor, stem), ("Appearance", base + 1, app, stem + "_Mesh"),
            ("Textures", base + 2, tex, stem + "_Atlas"), ("Anim", base + 3, clip, stem + "_Still"),
            ("AnimSet", base + 4, animset, stem + "_AnimSet")]
