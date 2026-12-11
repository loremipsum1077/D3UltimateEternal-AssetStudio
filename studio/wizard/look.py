"""The Look wizard: a stock actor or item with new textures and/or a reshaped body, added to the
game beside the stock one (nothing stock is replaced).

Steps: start from a stock actor; its new maps (pictures from Blender, each taking the place of
one stock map); an edited body (optional: the stock mesh exported with Export to Blender,
moved or sculpted, same vertices); review. The writer makes, under a block of new IDs:

    first ID +0     Actor       a copy of the stock actor, pointing at the Appearance below
             +1     Appearance  the stock body, every look's maps that the new pictures
                                replace pointing at them, and the edited vertices
             +2..+5 Textures    the new pictures (up to four maps), every mip level
             +8..   Material    copies of the stock master Materials that hold a replaced map

So the stock actor stays as it was and the new look is an actor of its own: `spawn <name>`
puts it in the game, and the Item wizard can give an item this actor as its look, so a
reskinned weapon or armour piece shows on the hero who equips it.
"""
import json
import math
import struct
from pathlib import Path

import numpy as np

from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 16
ACTOR_MONSTER = 1              # Actor eType of monsters: spawn places them
MAPS = 4                       # pictures a look can bring: map1..map4
MASTER_FIRST = 8               # copied master Materials: first ID + 8 ..
SCENE = {"images": tuple(f"map{i}" for i in range(1, MAPS + 1)), "meshes": ("body",)}


def stock_maps(ctx, actor_ref):
    """[(texture SNO, [slots])] the stock actor's look 0 draws with, diffuse maps first."""
    if ctx is None or ctx.gamedata is None or not actor_ref:
        return []
    import material_writer as mw
    gd = ctx.gamedata
    try:
        app_sno = gd.doc("Actor", actor_ref["sno"])["data"]["snoAppearance"]
        app = gd.read("Appearance", app_sno)
        maps = mw.textures_of(app, 0, lambda s: gd.read("Material", s))
    except (KeyError, ValueError, struct.error):
        return []
    return sorted(maps.items(), key=lambda kv: (1 not in kv[1], min(kv[1]), kv[0]))


def _map_default(i):
    def default(ctx, values):
        maps = stock_maps(ctx, values.get("start_from"))
        diffuse = [sno for sno, slots in maps if 1 in slots]
        if i < len(diffuse) and ctx is not None:
            try:
                return ctx.gamedata.ref("Textures", diffuse[i])
            except KeyError:
                return None
        return None
    return default


def _check_start(value, values, ctx):
    if ctx is None or ctx.gamedata is None:
        return None
    try:
        a = ctx.gamedata.doc("Actor", value["sno"])["data"]
    except (KeyError, ValueError):
        return "this actor cannot be read"
    if a.get("snoAppearance", -1) in (-1, None):
        return "this actor has no body to reskin"
    return None


def _check_maps(values, ctx):
    issues, used = [], {}
    pairs = [(i, values.get(f"map{i}_from"), values.get(f"map{i}")) for i in range(1, MAPS + 1)]
    if not any(img for _, _, img in pairs) and not values.get("body"):
        issues.append(Issue("bring at least one new map, or an edited body", "map1"))
    for i, stock, img in pairs:
        if img and not stock:
            issues.append(Issue("pick the stock map this picture replaces", f"map{i}_from"))
        if stock and img:
            if stock["sno"] in used:
                issues.append(Issue(f"map {used[stock['sno']]} already replaces this one", f"map{i}_from"))
            used[stock["sno"]] = i
    if ctx is not None and ctx.gamedata is not None and values.get("start_from"):
        drawn = {sno for sno, _ in stock_maps(ctx, values["start_from"])}
        for i, stock, img in pairs:
            if stock and img and drawn and stock["sno"] not in drawn:
                issues.append(Issue("the stock actor's look does not draw with this map", f"map{i}_from"))
    if ctx is not None and getattr(ctx, "body", None):
        for message, key in image_issues(ctx.body, values):
            issues.append(Issue(message, key))
    elif ctx is not None and hasattr(ctx, "image_size"):
        for i, _, img in pairs:
            size = ctx.image_size(img) if img else None
            message = validate.texture_size(*size, square=False, smallest=4, largest=2048) if size else None
            if message:
                issues.append(Issue(message, f"map{i}"))
    return issues


def _check_review(values, ctx):
    return list(ctx.writer_issues(values)) if ctx is not None else []


def _maps_fields():
    out = []
    for i in range(1, MAPS + 1):
        out.append(Field(f"map{i}_from", f"Map {i}: stock map it replaces", "stock", group="Textures",
                         default=_map_default(i - 1) if i == 1 else None, required=False,
                         help="The stock picture whose place the new one takes, in every look "
                              "that uses it" if i == 1 else ""))
        out.append(Field(f"map{i}", f"Map {i}: new picture", "image", required=False,
                         help="Square or not, 4 to 2048 pixels a side, powers of two; painted on "
                              "the stock map's UV layout" if i == 1 else ""))
    return tuple(out)


STEPS = (
    Step("start", "Start from a stock actor", (
        Field("start_from", "Stock actor", "stock", group="Actor", check=_check_start,
              default=lambda ctx, v: ctx.stock_ref("Actor", "Skeleton_A") if ctx else None,
              help="A monster, NPC, item or anything with a body: its new look is a copy of it"),
        Field("asset_name", "Asset name", "text", default="NewLook",
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="The new actor is AssetStudio_<asset name>; spawn it by that name"),
        validate.first_id(BLOCK),
    ), help="Pick what to reskin. Export to Blender (Library tab) brings its body and maps in "
            "to paint over or reshape."),
    Step("maps", "New maps", _maps_fields(), checks=(_check_maps,),
         help="Each new picture takes the place of one stock map. Leave a map empty to keep "
              "the stock one."),
    Step("body", "Edited body (optional)", (
        Field("body", "Edited mesh", "object", required=False,
              help="A mesh from Export to Blender (Appearance_<sno>_<n>), moved or sculpted; "
                   "keep its vertices (no adding or deleting)"),
    ), help="Reshape the body on the same rig: every mesh of that Appearance in the scene "
            "is read back."),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Check looks over every step; Stage files writes the private overlay, and Test "
              "in game spawns the new look beside the hero."),
)


def image_issues(body, values):
    out = []
    for i in range(1, MAPS + 1):
        img = body.get("images", {}).get(f"map{i}")
        if values.get(f"map{i}") and img is None:
            out.append((f"no picture exported for {values[f'map{i}']}", f"map{i}"))
        elif img is not None:
            h, w = img.shape[:2]
            message = validate.texture_size(w, h, square=False, largest=2048, smallest=4)
            if message:
                out.append((message, f"map{i}"))
    return out


class LookWriter(Writer):
    shelf = "look"
    block = BLOCK

    def value(self, key, default=None):
        v = self.project.get(key, default)
        return default if v is None else v

    @property
    def first(self):
        return int(self.value("first_id"))

    @property
    def stem(self):
        return "AssetStudio_" + self.value("asset_name")

    def maps(self):
        """[(index, stock texture SNO, new SNO)] of the maps that have a picture."""
        out = []
        for i in range(1, MAPS + 1):
            stock = self.project.stock.get(f"map{i}_from")
            if stock and self.value(f"map{i}"):
                out.append((i, stock["sno"], self.first + 1 + i))
        return out

    def stock_actor(self):
        return self.project.stock["start_from"]

    def masters(self):
        """{stock master Material: new ID} of the masters that hold a replaced map."""
        import material_writer as mw
        gd = self.gamedata
        app = gd.read("Appearance", self._app_sno())
        textures = {s for _, s, _ in self.maps()}
        out = {}
        for entry in mw.looks(app):
            m = entry["master"]
            if m >= 0 and m not in out and any(sno in textures for sno in
                                               mw.master_slots(gd.read("Material", m)).values()):
                out[m] = self.first + MASTER_FIRST + len(out)
        if len(out) > BLOCK - MASTER_FIRST:
            raise ValueError("the maps are in more master materials than the block has IDs for")
        return out

    def _app_sno(self):
        return self.gamedata.doc("Actor", self.stock_actor()["sno"])["data"]["snoAppearance"]

    def planned(self):
        b, stem = self.first, self.stem
        out = [("Actor", b, stem), ("Appearance", b + 1, stem + "_Body")]
        out += [("Textures", new, f"{stem}_Map{i}") for i, _, new in self.maps()]
        if self.gamedata is not None:
            try:
                out += [("Material", new, f"{stem}_Material{n + 1}")
                        for n, new in enumerate(self.masters().values())]
            except (KeyError, ValueError):
                pass
        return out

    def build(self):
        import material_writer as mw
        import texture_writer as tw
        from .overlay import Overlay
        gd, b, stem = self.gamedata, self.first, self.stem
        body = self.body or {}
        overlay = Overlay(self.target, gd)
        actor = gd.doc("Actor", self.stock_actor()["sno"])
        app_sno = actor["data"]["snoAppearance"]
        app = gd.read("Appearance", app_sno)
        maps = self.maps()
        masters = self.masters()
        copies = {}
        if maps:
            app, copies = mw.replace(app, {stock: new for _, stock, new in maps},
                                     lambda s: gd.read("Material", s), masters.__getitem__)
        if body.get("meshes"):
            app = reshape(app, body["meshes"])
        overlay.add("Appearance", b + 1, mw.set_id(app, b + 1), stem + "_Body")
        for i, stock, new in maps:
            img = body.get("images", {}).get(f"map{i}")
            if img is None:
                raise ValueError(f"map {i}: bring the picture from Blender first")
            header = gd.read("Textures", stock)[:16]
            if self.target.kind == "ps4" or gd.platform != "switch":
                header = None    # the PS4 pack keeps the Switch's texture version
            overlay.add("Textures", new, tw.make(new, img, "switch", header=header), f"{stem}_Map{i}")
        for n, (mid, data) in enumerate(sorted(copies.items())):
            overlay.add("Material", mid, data, f"{stem}_Material{n + 1}")
        actor["data"]["snoAppearance"] = b + 1
        overlay.add("Actor", b, gd.write("Actor", actor, b), stem)
        return overlay

    def launch(self):
        # A monster's look is spawned beside the hero; a weapon's or armour's (an item actor,
        # which spawn cannot place) is seen through an Item project that uses it.
        actor = self.gamedata.doc("Actor", self.stock_actor()["sno"])["data"]
        if actor.get("eType") != ACTOR_MONSTER:
            return {"actor": None, "zones": {}, "world": None, "commands": ["level 20"]}
        return {"actor": self.stem, "zones": {}, "world": None,
                "commands": ["level 20", f"spawn {self.stem} normal 8 0 calm"]}


def reshape(app, meshes):
    """The Appearance with each subobject's vertices moved: meshes {subobject: [[x, y, z]]}, in
    the order Export to Blender wrote them (every skin segment's vertices, one after another),
    in game units. The packed positions are requantised to the new bounds; normals of moved
    vertices are recomputed from their triangles."""
    import animation as ani
    from export_glb import appearance
    out = bytearray(app)
    b = ani.HEADER
    count = ani.uint(app, b + 0x60)
    table = b + ani.uint(app, b + 0x64)
    for key, positions in meshes.items():
        sub = int(key)
        if not 0 <= sub < count:
            raise ValueError(f"the body has no subobject {sub}")
        *_, primitives = appearance(app, sub)
        total = sum(len(p[0]) for p in primitives)
        new = np.asarray(positions, np.float64).reshape(-1, 3)
        if len(new) != total:
            raise ValueError(f"subobject {sub}: {len(new)} vertices, the stock body has {total}: "
                             "reshape it without adding or deleting vertices")
        if not np.isfinite(new).all():
            raise ValueError(f"subobject {sub}: a vertex is not a finite position")
        p = table + 0xf0 * sub
        lo, hi = new.min(axis=0), new.max(axis=0)
        step = np.maximum((hi - lo) / 65534.0, 1e-6)
        offset = lo + 32767.0 * step
        struct.pack_into("<3f", out, p + 0xd8, *offset)
        struct.pack_into("<3f", out, p + 0xe4, *step)
        start, size = ani.block(app, p + 0xb8, 0x228)
        at = 0
        for n, sk in enumerate(range(start, start + size, 0x68)):
            nv = ani.uint(app, sk + 0x18)
            vertices, _ = ani.block(app, sk + 0x28, 0x228)
            xyz, _j, _w, indices, normals = primitives[n][:5]
            old = np.asarray(xyz, np.float64)
            mine = new[at:at + nv]
            q = np.clip(np.round((mine - offset) / step), -32768, 32767).astype(np.int16)
            moved = np.linalg.norm(mine - old, axis=1) > 1e-4
            norms = np.asarray(normals, np.float64)
            if moved.any():
                tri = np.asarray(indices, np.int64).reshape(-1, 3)
                face = np.cross(mine[tri[:, 1]] - mine[tri[:, 0]], mine[tri[:, 2]] - mine[tri[:, 0]])
                acc = np.zeros_like(mine)
                for k in range(3):
                    np.add.at(acc, tri[:, k], face)
                length = np.linalg.norm(acc, axis=1)
                ok = moved & (length > 0)
                norms[ok] = acc[ok] / length[ok][:, None]
            for v in range(nv):
                at_v = vertices + v * 36
                struct.pack_into("<3h", out, at_v, *q[v])
                if moved[v]:
                    struct.pack_into("<3B", out, at_v + 8,
                                     *[int(max(0, min(255, round((c + 1) * 127.5)))) for c in norms[v]])
            at += nv
    return bytes(out)


def load_body(folder):
    """What Blender exported for a look: map<i>.png pictures and meshes.json (optional)."""
    import texture_writer as tw
    folder = Path(folder)
    body = {"images": {}, "meshes": {}}
    for i in range(1, MAPS + 1):
        path = folder / f"map{i}.png"
        if path.is_file():
            body["images"][f"map{i}"] = tw.read_png(path.read_bytes())
    path = folder / "meshes.json"
    if path.is_file():
        body["meshes"] = json.loads(path.read_text())
    return body


WIZARD = Wizard("look", "Look", STEPS, LookWriter,
                "A stock actor or item with new maps or a reshaped body, as a new actor of its own")
