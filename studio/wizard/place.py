"""The Place wizard: a zone of the player's own, on NSD3Recomp's hideout and zone builders.

A place is a zone file (NSD3Recomp docs/ZONES.md): the game's own tiles by name and position,
where heroes arrive, a waypoint, a boss, ways out, whose monsters live there and how many, whose
sky, weather and music, its name and its pin on an act's map. The game builds it from the
player's own copy each time it starts, so the file holds no game data.

The tiles come from one of three places:

    sample    a small Cathedral layout, to try the wizard
    zone      a zone or layout file made in the game's Zone builder (or by hand)
    blender   a top-down layout in Blender: tile footprints the add-on brings in, empties for
              the start, waypoint, boss and ways out, and meshes of the author's own as props

The author's own monsters come in through their Monster projects' overlays (or an Item
project's that a monster drops), each at a share of the zone's ordinary groups. Props are
original meshes from Blender: each kind gets its files (prop_writer.py), and each tile a prop
stands on gets a copy with the prop's outline cut out of its ground (navzone.py), so heroes and
monsters walk around it.

    first ID +0 .. +19   up to four kinds of prop, five files each (prop_writer.FILES)
             +20 .. +31  copies of the tiles props stand on
"""
import json
import math
from pathlib import Path

import zone_file

from .model import Field, Issue, Step, Wizard
from . import validate
from .writer import Writer

BLOCK = 32
MAX_PROP_KINDS = 4
TILE_COPIES = 20                      # the first tile copy's offset in the block
MAX_TILE_COPIES = BLOCK - TILE_COPIES
MONSTER_SLOTS = (1, 2)

# The sample: the Cathedral rooms the Monster wizard's zone has.
SAMPLE = {
    "world": "a1trDun_Level04",
    "scenes": [{"name": n, "x": x, "y": y} for n, x, y in (
        ("trDun_Cath_E_Entrance_02", 480, 240), ("trDun_Cath_NSW_01", 480, 480),
        ("trDun_Cath_SE_02", 240, 480), ("trDun_Cath_NE_Hall_01", 720, 480),
        ("trDun_Cath_SEW_02", 240, 720), ("trDun_Cath_NS_01", 480, 720),
        ("trDun_Cath_NEW_01", 720, 720), ("trDun_Cath_SW_Hall_01", 240, 960),
        ("trDun_Cath_NSE_01", 480, 960), ("trDun_Cath_NW_Hall_01", 720, 960),
        ("trDun_Cath_EW_02", 480, 1200), ("trDun_Cath_W_01", 480, 1440))],
    "placed": [{"kind": "start", "x": 545, "y": 400, "angle": 90}],
}


def ident(text):
    from .monster import ident as monster_ident
    return monster_ident(text)


def zone_name(asset_name):
    return f"studio-place-{asset_name.lower()}"


def _check_overlay(value, values, ctx):
    from .overlay import read_manifest
    try:
        manifest = read_manifest(value)
    except (OSError, ValueError):
        manifest = None
    if manifest is None:
        return "not a staged overlay: stage the Monster project first"
    if not monster_actors(manifest):
        return "that overlay has no monster of a project (stage a Monster project, or an Item one it drops)"
    return None


def monster_actors(manifest):
    """The new monsters' actor names in a staged overlay: actors with a Monster file of the
    same name (a Monster project's, or one an Item project's overlay brought along)."""
    files = manifest.get("files", [])
    monsters = {f["name"] for f in files if f["group"] == "Monster"}
    return [f["name"] for f in files if f["group"] == "Actor" and f["name"] in monsters]


def read_layout(values, body=None):
    """The layout the answers name, as zone_file's dict (no settings yet)."""
    source = values.get("layout_from") or "sample"
    if source == "sample":
        return json.loads(json.dumps(SAMPLE))
    if source == "zone":
        path = values.get("layout_file")
        if not path:
            raise ValueError("pick the zone or layout file")
        return zone_file.read(Path(path).expanduser().read_text(encoding="utf-8"))
    if body is None or "layout" not in body:
        raise ValueError("export the layout from Blender first")
    return json.loads(json.dumps(body["layout"]))


def _check_layout(values, ctx):
    try:
        layout = read_layout(values, getattr(ctx, "body", None))
    except FileNotFoundError:
        return [Issue("no such file", "layout_file")]
    except (OSError, ValueError) as err:
        if values.get("layout_from") == "blender" and getattr(ctx, "body", None) is None:
            if getattr(ctx, "scene", None) is not None and not values.get("layout"):
                return [Issue("pick the layout's root empty (New layout makes one)", "layout")]
            return []                       # checked again once the add-on has exported it
        return [Issue(str(err), "layout_file" if values.get("layout_from") == "zone" else "layout")]
    issues = []
    tiles = [s for s in layout["scenes"] if not s.get("fill")]
    if not tiles:
        issues.append(Issue("the layout has no tiles", "layout_from"))
    if not any(p["kind"] == "start" for p in layout["placed"]):
        issues.append(Issue("the layout has no start: add an empty named start", "layout_from"))
    gd = getattr(ctx, "gamedata", None)
    if gd is not None:
        missing = sorted({s["name"] for s in layout["scenes"] if not gd.has_name("Scene", s["name"])})
        if missing:
            issues.append(Issue(f"tiles this copy does not have: {', '.join(missing[:4])}", "layout_from"))
    kinds = {p["prop"] for p in layout["placed"] if p["kind"] == "prop"}
    if len(kinds) > MAX_PROP_KINDS:
        issues.append(Issue(f"at most {MAX_PROP_KINDS} kinds of prop in one place", "layout_from"))
    body = getattr(ctx, "body", None)
    if body is not None and not body.get("preview"):
        import prop_writer
        for kind in sorted(kinds):
            prop = body.get("props", {}).get(kind)
            if prop is None:
                issues.append(Issue(f"prop {kind}: its mesh was not exported", "layout"))
                continue
            for message in prop_writer.issues(prop["mesh"], prop.get("atlas")):
                issues.append(Issue(f"prop {kind}: {message}", "layout"))
    return issues


def _check_monsters(values, ctx):
    total = sum(float(values.get(f"share_{i}") or 0) for i in MONSTER_SLOTS
                if values.get(f"monster_overlay_{i}"))
    if total > 100:
        return [Issue("the shares come to more than 100%", "share_1")]
    return []


def _check_review(values, ctx):
    plan = getattr(ctx, "writer_issues", None)
    return plan(values) if plan is not None else []


STEPS = (
    Step("start", "Name and map", (
        Field("display_name", "Name", "text", default="The Sunken Reliquary",
              check=lambda v, vals, ctx: validate.display_name(v),
              help="The zone's name on the map and over the screen"),
        Field("asset_name", "Asset name", "text", default=lambda ctx, v: ident(v.get("display_name")),
              check=lambda v, vals, ctx: validate.asset_name(v),
              help="Files are named AssetStudio_<asset name>"),
        validate.first_id(BLOCK),
        Field("act", "Act whose map it is on", "choice", default="1",
              choices=(("1", "Act I"), ("2", "Act II"), ("3", "Act III"), ("4", "Act IV"),
                       ("5", "Act V"), ("6", "Act VI (a page of your own)"))),
        Field("pin_x", "Map pin x", "int", required=False, minimum=0, maximum=4096,
              help="Where its pin goes on the act's map; empty: wherever there is room"),
        Field("pin_y", "Map pin y", "int", required=False, minimum=0, maximum=4096),
    ), help="Name the place and say which act's map it goes on."),
    Step("layout", "Tiles", (
        Field("layout_from", "Tiles from", "choice", default="sample",
              choices=(("sample", "A small Cathedral (to try it)"),
                       ("zone", "A zone or layout file from the game's builder"),
                       ("blender", "A layout in Blender"))),
        Field("layout_file", "Zone or layout file", "file", when=lambda v: v.get("layout_from") == "zone",
              help="<save folder>/zones/<name>.txt, or hideout/layout.txt"),
        Field("layout", "Layout (Blender)", "object", required=False,
              when=lambda v: v.get("layout_from") == "blender",
              help="The empty the add-on's Place tools made: tiles, markers and props are its children "
                   "(from the command line, --body names the folder the add-on exported instead)"),
        Field("lit", "Lanterns over every floor", "bool", default=False,
              help="Dungeon tiles are dark without the hero's light; lanterns light them up"),
    ), checks=(_check_layout,),
        help="Lay the game's tiles out: from the builder's file, or in Blender as seen from above."),
    Step("things", "Start, waypoint, boss, ways out", (
        Field("waypoint", "A waypoint by the start", "bool", default=True,
              help="Unless the layout has one"),
        Field("boss", "Boss", "stock", group="Actor", required=False,
              help="Waits where the layout's boss marker is (or in the tile furthest from the "
                   "start) until a hero comes near; the zone is cleared when it dies"),
        Field("exit_town", "A way out to town by the start", "bool", default=True,
              help="Unless the layout has ways out of its own"),
    )),
    Step("monsters", "Monsters", (
        Field("spawn_like", "Monsters of", "stock", group="LevelArea",
              default=lambda ctx, v: ctx.stock_ref("LevelArea", "A1_trDun_Level04") if ctx else None,
              help="The place whose monsters, elites, chests and shrines the zone borrows"),
        Field("density", "How many", "float", default=1.0, minimum=0, maximum=10,
              help="0 none, 1 as usual, up to 10 (a horde)"),
        Field("monster_overlay_1", "Monster project's overlay", "folder", required=False,
              check=_check_overlay, help="A Monster project you staged (or an Item project its monster drops)"),
        Field("share_1", "Its share of the groups (%)", "float", default=50, minimum=1, maximum=100,
              when=lambda v: bool(v.get("monster_overlay_1"))),
        Field("monster_overlay_2", "Another Monster project's overlay", "folder", required=False,
              check=_check_overlay),
        Field("share_2", "Its share of the groups (%)", "float", default=25, minimum=1, maximum=100,
              when=lambda v: bool(v.get("monster_overlay_2"))),
    ), checks=(_check_monsters,)),
    Step("look", "Sky, weather and props", (
        Field("world", "Sky, weather and music of", "stock", group="Worlds",
              default=lambda ctx, v: ctx.stock_ref("Worlds", "a1trDun_Level04") if ctx else None,
              help="A world of the game's: its sky, weather, music and lighting"),
        Field("prop_blocks", "Props stop", "choice", default="all",
              choices=(("all", "Everyone and every missile"), ("walk", "Walkers only (missiles fly over)"))),
        Field("prop_margin", "Room around props (feet)", "float", default=1.0, minimum=0, maximum=10,
              help="How far from a prop's outline the ground is cut"),
    )),
    Step("review", "Review and stage", (), checks=(_check_review,),
         help="Check looks over every step; Stage files writes the private overlay, and Test "
              "in game stages it and starts your test build in the place."),
)


class PlaceWriter(Writer):
    shelf = "place"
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

    def layout(self):
        return read_layout({**self.project.inputs, **self.project.stock}, self.body)

    def prop_kinds(self, layout=None):
        layout = layout or self.layout()
        return sorted({p["prop"] for p in layout["placed"] if p["kind"] == "prop"})

    def prop_stem(self, i):
        return f"{self.stem}_Prop{i + 1}"

    def tile_stem(self, i):
        return f"{self.stem}_Tile{i + 1}"

    # Tiles and where props stand.
    def tile_sizes(self, layout):
        import navzone
        sizes = {}
        for s in layout["scenes"]:
            if s["name"] not in sizes:
                sizes[s["name"]] = navzone.size(self.gamedata.doc("Scene", s["name"])["data"])
        return sizes

    def props_by_tile(self, layout):
        """{index of a tile in layout["scenes"]: [placed props on it]}."""
        sizes = self.tile_sizes(layout)
        out = {}
        for p in layout["placed"]:
            if p["kind"] != "prop":
                continue
            for i, s in enumerate(layout["scenes"]):
                w, h = sizes[s["name"]]
                if s["x"] <= p["x"] < s["x"] + w and s["y"] <= p["y"] < s["y"] + h and not s.get("fill"):
                    out.setdefault(i, []).append(p)
                    break
            else:
                raise ValueError(f"a {p['prop']} prop at {p['x']:g}, {p['y']:g} is on no tile")
        return out

    def planned(self):
        rows = []
        if self.gamedata is None:
            return rows
        layout = self.layout()
        for i, kind in enumerate(self.prop_kinds(layout)):
            b = self.first + i * 5
            s = self.prop_stem(i)
            rows += [("Actor", b, s), ("Appearance", b + 1, s + "_Mesh"), ("Textures", b + 2, s + "_Atlas"),
                     ("Anim", b + 3, s + "_Still"), ("AnimSet", b + 4, s + "_AnimSet")]
        for n, _ in enumerate(sorted(self.props_by_tile(layout))):
            rows.append(("Scene", self.first + TILE_COPIES + n, self.tile_stem(n)))
        return rows

    def issues(self):
        from .writer import _collisions
        issues = []
        try:
            layout = self.layout()
            if len(self.prop_kinds(layout)) > MAX_PROP_KINDS:
                issues.append(Issue(f"at most {MAX_PROP_KINDS} kinds of prop"))
            if self.gamedata is not None and len(self.props_by_tile(layout)) > MAX_TILE_COPIES:
                issues.append(Issue(f"props stand on more than {MAX_TILE_COPIES} tiles"))
        except (KeyError, ValueError) as err:
            return [Issue(str(err))]
        return issues + _collisions(self)

    # The files.
    def build(self):
        import navzone
        import prop_writer
        from .overlay import Overlay, read_manifest
        gd = self.gamedata
        overlay = Overlay(self.target, gd)
        layout = self.layout()
        monsters = []
        for i in MONSTER_SLOTS:
            folder = self.value(f"monster_overlay_{i}")
            if not folder:
                continue
            manifest = overlay.include(folder)
            share = float(self.value(f"share_{i}", 50))
            for actor in monster_actors(manifest):
                monsters.append({"actor": actor, "share": share})
        # Props: each kind's files, then the tiles they stand on, with holes cut.
        kinds = self.prop_kinds(layout)
        stems = {}
        for i, kind in enumerate(kinds):
            prop = (self.body or {}).get("props", {}).get(kind)
            if prop is None:
                raise ValueError(f"prop {kind}: export the layout from Blender with its meshes")
            for group, sno, data, name in prop_writer.files(gd, prop["mesh"], self.first + i * 5,
                                                            self.prop_stem(i), prop.get("atlas")):
                overlay.add(group, sno, data, name)
            stems[kind] = self.prop_stem(i)
        flags = navzone.BLOCK if self.value("prop_blocks", "all") == "all" else navzone.WALL
        margin = float(self.value("prop_margin", 1.0))
        for n, (index, props) in enumerate(sorted(self.props_by_tile(layout).items())):
            tile = layout["scenes"][index]
            doc = gd.doc("Scene", tile["name"])
            scene = doc["data"]
            if not navzone.reproducible(scene):
                raise ValueError(f"{tile['name']}: the studio cannot change this tile's ground yet "
                                 "(an outdoor edge tile?): put the props on another tile")
            outlines = []
            for p in props:
                # The prop stands on the ground as it was; the game would not find any there now.
                z = navzone.height_at(scene, p["x"] - tile["x"], p["y"] - tile["y"])
                p["z"] = round(z if z is not None else tile.get("z", 0), 3)
                mesh = self.body["props"][p["prop"]]["mesh"]
                outlines.append(navzone.footprint(prop_writer.ground_points(mesh), p["x"] - tile["x"],
                                                  p["y"] - tile["y"], p.get("angle", 0), p.get("scale", 1), margin))
            navzone.carve(scene, outlines, flags)
            sno = self.first + TILE_COPIES + n
            overlay.add("Scene", sno, gd.write("Scene", doc, sno), self.tile_stem(n))
            tile["name"] = self.tile_stem(n)
        self.built_zone = self.zone_text(layout, monsters, stems)
        overlay.text(f"{zone_name(self.value('asset_name'))}.zone.txt", self.built_zone)
        return overlay

    def zone_text(self, layout, monsters, stems=None):
        """The zone file: the layout with the answers' settings, things and props."""
        stems = stems or {}
        out = {"title": self.value("display_name"), "act": int(self.value("act", 1)),
               "world": (self.project.stock.get("world") or {}).get("name") or layout.get("world")
               or "a1trDun_Level04",
               "spawnlike": (self.project.stock.get("spawn_like") or {}).get("name") or "A1_trDun_Level04",
               "density": float(self.value("density", 1.0)), "monsters": monsters,
               "scenes": [], "placed": []}
        if self.value("pin_x") is not None and self.value("pin_y") is not None:
            out["pin"] = [int(self.value("pin_x")), int(self.value("pin_y"))]
        for s in layout["scenes"]:
            s = dict(s)
            if self.value("lit") and not s.get("fill"):
                s["lit"] = True
            out["scenes"].append(s)
        placed = layout["placed"]
        start = next(p for p in placed if p["kind"] == "start")
        for p in placed:
            if p["kind"] == "prop":
                thing = {"kind": "place", "actor": stems.get(p["prop"], p["prop"]), "x": p["x"],
                         "y": p["y"], "angle": p.get("angle", 0), "scale": p.get("scale", 1)}
                if p.get("z") is not None:
                    thing["z"] = p["z"]
                out["placed"].append(thing)
            elif p["kind"] == "waypoint":
                out["placed"].append({"kind": "place", "actor": "Waypoint", "x": p["x"], "y": p["y"], "angle": 0})
            elif p["kind"] == "boss":
                if self.project.stock.get("boss") or p.get("actor"):
                    actor = (self.project.stock.get("boss") or {}).get("name") or p["actor"]
                    out["placed"].append({**p, "actor": actor})
            else:
                out["placed"].append(dict(p))
        kinds = {p["kind"] for p in out["placed"]} | {p.get("actor") for p in out["placed"]}
        if self.value("waypoint", True) and "Waypoint" not in kinds:
            out["placed"].append({"kind": "place", "actor": "Waypoint", "x": start["x"] + 15,
                                  "y": start["y"] + 25, "angle": 0})
        if self.value("exit_town", True) and "exit" not in kinds:
            out["placed"].append({"kind": "exit", "to": "town", "x": start["x"] - 20, "y": start["y"],
                                  "angle": start.get("angle", 0)})
        if self.project.stock.get("boss") and "boss" not in kinds:
            far = self.furthest_tile(layout, start)
            out["placed"].append({"kind": "boss", "actor": self.project.stock["boss"]["name"],
                                  "x": far[0], "y": far[1], "angle": 0})
        return zone_file.write(out)

    def furthest_tile(self, layout, start):
        """The middle of the tile furthest from the start."""
        sizes = self.tile_sizes(layout) if self.gamedata is not None else {}
        best, where = -1, (start["x"], start["y"])
        for s in layout["scenes"]:
            if s.get("fill"):
                continue
            w, h = sizes.get(s["name"], (240, 240))
            x, y = s["x"] + w / 2, s["y"] + h / 2
            d = math.hypot(x - start["x"], y - start["y"])
            if d > best:
                best, where = d, (round(x), round(y))
        return where

    def launch(self):
        name = zone_name(self.value("asset_name"))
        zone = getattr(self, "built_zone", None)
        if zone is None:
            zone = self.plan_zone()
        # A new save has no zone but this one, so the developer start puts the throwaway hero
        # straight into it.
        return {"actor": None, "zones": {name: zone}, "world": "W_D3Mod_Zone_1",
                "commands": ["level 20"], "mods": {"hideout": "1"}}

    def plan_zone(self):
        """The zone file as build() makes it, without the props' heights (those need the tiles)."""
        monsters = []
        for i in MONSTER_SLOTS:
            folder = self.value(f"monster_overlay_{i}")
            if folder:
                from .overlay import read_manifest
                manifest = read_manifest(folder) or {}
                monsters += [{"actor": a, "share": float(self.value(f"share_{i}", 50))}
                             for a in monster_actors(manifest)]
        layout = self.layout()
        stems = {k: self.prop_stem(i) for i, k in enumerate(self.prop_kinds(layout))}
        if self.gamedata is not None:
            for n, index in enumerate(sorted(self.props_by_tile(layout))):
                layout["scenes"][index]["name"] = self.tile_stem(n)
        return self.zone_text(layout, monsters, stems)


# What this shelf brings from Blender: the layout under its root object, with its props.
SCENE = {"layouts": ("layout",)}


def load_body(folder):
    """A layout exported from Blender (blender_body.export_scene): layout.json, and for each
    kind of prop props/<kind>.json (its mesh) and props/<kind>.rgba (its atlas, if any)."""
    folder = Path(folder)
    path = folder / "layout.json"
    if not path.is_file():
        return {}
    body = {"layout": json.loads(path.read_text()), "props": {}}
    for mesh in sorted((folder / "props").glob("*.json")):
        prop = {"mesh": json.loads(mesh.read_text())}
        atlas = mesh.with_suffix(".rgba")
        if atlas.is_file():
            raw = atlas.read_bytes()
            size = math.isqrt(len(raw) // 4)
            if size * size * 4 != len(raw):
                raise ValueError(f"{atlas.name} is not a square RGBA image")
            prop["atlas"] = (size, raw)
        body["props"][mesh.stem] = prop
    return body


def body_issues(body):
    import prop_writer
    issues = []
    for kind, prop in sorted((body or {}).get("props", {}).items()):
        issues += [Issue(f"prop {kind}: {m}", "layout") for m in prop_writer.issues(prop["mesh"], prop.get("atlas"))]
    return issues


WIZARD = Wizard("place", "Place", STEPS, PlaceWriter,
                "A zone of your own from the game's tiles, with your monsters and props")
