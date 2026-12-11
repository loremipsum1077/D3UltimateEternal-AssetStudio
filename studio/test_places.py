"""Phase 5: scene ground (navzone), zone files, the Place wizard and recipes, on made-up data."""
import copy
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

import navzone
import prop_writer
import recipe
import zone_file
from wizard import place, shelves
from wizard.context import Context
from wizard.project import Project


def scene(cells, width=20, height=20, z=0.0):
    """A made-up Scene's ground: `cells` [(x0, y0, x1, y1, flags)] in feet."""
    n = round(width / navzone.SQUARE), round(height / navzone.SQUARE)
    s = {"tNavZoneDef": {"flGridSizeFeet": 10.0, "arNavCells": [
            {"tMin": [x0, y0, z], "tMax": [x1, y1, z], "uFlags": f, "uNeighborCount": 0, "uNeighborOffset": 0}
            for x0, y0, x1, y1, f in cells]},
         "tNavMeshData": {"nSizeX": n[0], "nSizeY": n[1], "nEdgeLeftSize": 0, "nEdgeRightSize": 0,
                          "nEdgeTopSize": 0, "nEdgeBottomSize": 0, "flMinZ": z, "flMaxZ": z,
                          "tEdge": {"wdSquareZ": z, "dwSquareFlags": 0},
                          "arNumNodesForDistByLevelArea": [n[0] * n[1]],
                          "ptCompNavMeshArraySquares": [{"wdSquareZ": 0, "dwSquareFlags": navzone.WALK}
                                                        for _ in range(n[0] * n[1])]}}
    return navzone.rebuild(s)


def box_mesh(w=2, d=2, h=6):
    corners = [(-w, -d, 0), (w, -d, 0), (w, d, 0), (-w, d, 0), (-w, -d, h), (w, -d, h), (w, d, h), (-w, d, h)]
    return {"bones": ["root"], "vertices": [[list(c), [0, 0, 1], [.5, .5], [[0, 1.0]]] for c in corners],
            "triangles": [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4]]}


class NavZone(unittest.TestCase):
    def test_one_cell(self):
        s = scene([(0, 0, 20, 20, 1)])
        z = s["tNavZoneDef"]
        self.assertEqual(z["arBorderData"], [{"uCellIndex": 0, "uBorderFlags": 15}])
        self.assertEqual(z["arNavCellNeighbors"], [{"uCellFlags": 0xFFFF, "uCellIndex": 0x8000}])
        self.assertEqual(z["tGridSize"], [2, 2])
        self.assertEqual([g["uCellCount"] for g in z["arGridSquares"]], [1, 1, 1, 1])

    def test_neighbours_and_flags(self):
        s = scene([(0, 0, 10, 20, 1 | 0x1000), (10, 0, 20, 10, 1), (10, 10, 20, 20, 64)])
        z = s["tNavZoneDef"]
        cell = z["arNavCells"][0]
        listed = z["arNavCellNeighbors"][cell["uNeighborOffset"]:cell["uNeighborOffset"] + cell["uNeighborCount"]]
        self.assertEqual([n["uCellIndex"] for n in listed], [1, 2, 0x8000])
        other = z["arNavCells"][1]
        first = z["arNavCellNeighbors"][other["uNeighborOffset"]]
        self.assertEqual(first, {"uCellFlags": 1, "uCellIndex": 0}, "the corner bit is left out")
        self.assertEqual(z["arGridSquares"][3]["uCellFlags"], 64)
        # A grid square over two cells has the AND of their flags, and lists both.
        mixed = scene([(0, 0, 15, 20, 1 | 2), (15, 0, 20, 20, 2 | 64)])["tNavZoneDef"]
        self.assertEqual(mixed["arGridSquares"][1]["uCellFlags"], 2)
        self.assertEqual(mixed["arGridSquares"][1]["uCellCount"], 2)

    def test_carve(self):
        s = scene([(0, 0, 20, 20, 1)])
        lost = navzone.carve(s, [[(7.5, 7.5), (12.5, 7.5), (12.5, 12.5), (7.5, 12.5)]])
        self.assertEqual(lost, 4)
        self.assertFalse(navzone.walkable_at(s, 10, 10))
        self.assertTrue(navzone.walkable_at(s, 2, 2))
        cells = s["tNavZoneDef"]["arNavCells"]
        area = sum((c["tMax"][0] - c["tMin"][0]) * (c["tMax"][1] - c["tMin"][1]) for c in cells)
        self.assertAlmostEqual(area, 400)
        blocked = [c for c in cells if c["uFlags"] == navzone.BLOCK]
        self.assertEqual(len(blocked), 1)
        self.assertTrue(navzone.reproducible(s))
        squares = navzone.squares(s)
        self.assertEqual(squares[4 * 8 + 4][1], navzone.BLOCK)
        self.assertEqual(s["tNavMeshData"]["arNumNodesForDistByLevelArea"], [60])

    def test_carve_leaves_walls(self):
        s = scene([(0, 0, 10, 20, 1), (10, 0, 20, 20, navzone.WALL)])
        before = copy.deepcopy(s["tNavZoneDef"]["arNavCells"][1])
        navzone.carve(s, [[(12, 2), (18, 2), (18, 8)]])
        self.assertIn(before, s["tNavZoneDef"]["arNavCells"])

    def test_footprint(self):
        hull = navzone.footprint([(-1, -1), (1, -1), (1, 1), (-1, 1), (0, 0)], 10, 10, 90, scale=2)
        self.assertEqual(len(hull), 4)
        self.assertTrue(navzone.inside(hull, 10, 10))
        self.assertFalse(navzone.inside(hull, 13, 10))
        with self.assertRaises(ValueError):
            navzone.convex_hull([(0, 0), (1, 1)])

    def test_height(self):
        s = scene([(0, 0, 20, 20, 1)], z=3.5)
        self.assertEqual(navzone.height_at(s, 5, 5), 3.5)
        self.assertIsNone(navzone.height_at(s, 50, 5))


class ZoneFiles(unittest.TestCase):
    TEXT = """# made up
title The Test Vault
act 2
world SomeWorld
spawnlike SomeArea
density 1.5
pin 10 20
monster SomeMonster 40
scene Tile_A 0 0
scene Tile_B 240 0 0 fill lit
start 30 40 90
place Waypoint 50 40 0
place AProp 60 60 45 1.5 2
boss SomeBoss 400 40 180
exit town 20 40 270
"""

    def test_round_trip(self):
        layout = zone_file.read(self.TEXT)
        self.assertEqual(layout["title"], "The Test Vault")
        self.assertEqual([s["name"] for s in layout["scenes"]], ["Tile_A", "Tile_B"])
        self.assertTrue(layout["scenes"][1]["fill"])
        kinds = [p["kind"] for p in layout["placed"]]
        self.assertEqual(kinds, ["start", "place", "place", "boss", "exit"])
        again = zone_file.read(zone_file.write(layout))
        self.assertEqual(again["scenes"], layout["scenes"])
        self.assertEqual(again["placed"], layout["placed"])
        self.assertEqual(again["monsters"], layout["monsters"])


class Places(unittest.TestCase):
    def test_shelf(self):
        sh = shelves.shelf("place")
        self.assertTrue(sh.ready)
        self.assertEqual([s.key for s in sh.wizard.steps][0], "start")

    def test_sample_layout(self):
        layout = place.read_layout({"layout_from": "sample"})
        self.assertTrue(layout["scenes"])
        self.assertEqual(place.zone_name("Vault"), "studio-place-vault")

    def test_blender_layout_checks(self):
        body = {"layout": {"scenes": [{"name": "Tile_A", "x": 0, "y": 0}],
                           "placed": [{"kind": "prop", "prop": "pillar", "x": 5, "y": 5, "angle": 0, "scale": 1}]},
                "props": {"pillar": {"mesh": box_mesh()}}}
        values = {"layout_from": "blender", "layout": "Layout"}
        found = [str(i) for i in place._check_layout(values, Context(body=body))]
        self.assertTrue(any("no start" in t for t in found), found)
        body["props"] = {}
        found = [str(i) for i in place._check_layout(values, Context(body=body))]
        self.assertTrue(any("not exported" in t for t in found), found)
        body["preview"] = True       # the add-on's look before Stage exports the meshes
        found = [str(i) for i in place._check_layout(values, Context(body=body))]
        self.assertFalse(any("not exported" in t for t in found), found)

    def test_load_body(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            (tmp / "props").mkdir()
            (tmp / "layout.json").write_text(json.dumps({"scenes": [], "placed": []}))
            (tmp / "props" / "pillar.json").write_text(json.dumps(box_mesh()))
            (tmp / "props" / "pillar.rgba").write_bytes(bytes(32 * 32 * 4))
            body = place.load_body(tmp)
            self.assertEqual(body["props"]["pillar"]["atlas"][0], 32)
            self.assertEqual(place.body_issues(body), [])
            (tmp / "props" / "pillar.rgba").write_bytes(bytes(30))
            with self.assertRaises(ValueError):
                place.load_body(tmp)
        finally:
            shutil.rmtree(tmp)

    def test_prop_issues(self):
        self.assertEqual(prop_writer.issues(box_mesh(), (64, b"")), [])
        self.assertTrue(prop_writer.issues(box_mesh(w=500)))
        self.assertTrue(prop_writer.issues(box_mesh(), (60, b"")))
        self.assertEqual(len(prop_writer.ground_points(box_mesh())), 8)


class Recipes(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="d3-recipe-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def overlay(self, name, project, inputs):
        """A made-up staged overlay: its manifest and its kept inputs, no game files."""
        folder = self.tmp / name
        (folder / recipe.INPUTS).mkdir(parents=True)
        for rel, data in inputs.items():
            p = folder / recipe.INPUTS / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        (folder / "studio_overlay.json").write_text(json.dumps(
            {"format": "d3-studio-overlay", "version": 1, "build": "ps4", "files": [], "shelf": project.shelf,
             "project": project.to_json(), "inputs": sorted(inputs)}))
        return folder

    def place_project(self, **inputs):
        p = Project("place")
        p.inputs.update({"display_name": "The Test Vault", "asset_name": "TestVault", "first_id": 900000,
                         "layout_from": "blender", "layout": "Layout", **inputs})
        p.stock["world"] = {"group": "Worlds", "sno": 1, "name": "SomeWorld"}
        return p

    def layout_inputs(self):
        layout = {"scenes": [{"name": "Tile_A", "x": 0, "y": 0}], "placed": [{"kind": "start", "x": 5, "y": 5, "angle": 0}]}
        return {"body/layout.json": json.dumps(layout).encode(), "body/props/pillar.json": json.dumps(box_mesh()).encode(),
                "body/props/pillar.rgba": bytes(range(256)) * 16}

    def test_pack_and_check(self):
        sound = self.overlay("sound", self.sound_project(), {"files/sound_file/chime.wav": self.wav()})
        vault = self.overlay("vault", self.place_project(monster_overlay_1=str(sound)), self.layout_inputs())
        out = recipe.pack([vault], self.tmp / "vault.d3recipe", zip_too=True)
        doc = json.loads((out / "recipe.json").read_text())
        self.assertEqual([e["id"] for e in doc["projects"]], ["chime", "testvault"])
        self.assertEqual(doc["projects"][1]["needs"], ["chime"])
        self.assertEqual(doc["made_on"], "ps4")
        vault_project = json.loads((out / "projects" / "testvault.json").read_text())
        self.assertEqual(vault_project["inputs"]["monster_overlay_1"], "@project:chime")
        chime = json.loads((out / "projects" / "chime.json").read_text())
        self.assertEqual(chime["inputs"]["sound_file"], "@input:files/sound_file/chime.wav")
        self.assertEqual(recipe.check(out), [])
        self.assertEqual(recipe.check(Path(f"{out}.zip")), [])
        with recipe.Opened(Path(f"{out}.zip")) as opened:
            e = opened.doc["projects"][1]
            self.assertEqual(opened.input(e, "body/props/pillar.rgba"), bytes(range(256)) * 16)
        for f in out.rglob("*"):
            self.assertNotIn(str(self.tmp), f.read_text() if f.is_file() else "")

    def sound_project(self):
        p = Project("sound")
        p.inputs.update({"asset_name": "Chime", "sound_file": str(self.tmp / "elsewhere" / "chime.wav")})
        return p

    @staticmethod
    def wav():
        import struct
        data = bytes(800)
        return b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack(
            "<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16) + b"data" + struct.pack("<I", len(data)) + data

    def test_check_refuses(self):
        vault = self.overlay("vault", self.place_project(), self.layout_inputs())
        out = recipe.pack([vault], self.tmp / "vault.d3recipe")
        project = out / "projects" / "testvault.json"
        doc = json.loads(project.read_text())
        doc["inputs"]["display_name"] = "/Users/somebody/Desktop"
        project.write_text(json.dumps(doc))
        self.assertTrue(any("private detail" in p for p in recipe.check(out)))
        project.write_text(json.dumps(dict(doc, inputs=dict(doc["inputs"], display_name="Vault"))))
        (out / "stray.bin").write_bytes(b"\x00" * 10)
        self.assertTrue(any("not a part of a recipe" in p for p in recipe.check(out)))

    def test_inputs_must_be_the_users(self):
        self.assertIsNone(recipe._input_problem("body/layout.json", b'{"scenes": [], "placed": []}'))
        self.assertTrue(recipe._input_problem("body/a.json", b'{"something": 1}'))
        self.assertTrue(recipe._input_problem("files/x/a.wav", b"PK\x03\x04rest"))
        self.assertTrue(recipe._input_problem("files/x/a.ogg", b"\xef\xbe\xad\xde"))
        self.assertTrue(recipe._input_problem("body/a.rgba", bytes(30)))
        self.assertTrue(recipe._input_problem("body/a.exe", b"x"))
        self.assertTrue(recipe.digest(b"x").startswith("sha256-"))

    def test_zip_slip(self):
        bad = self.tmp / "bad.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../evil.json", "{}")
        self.assertTrue(recipe.check(bad))
        with self.assertRaises(recipe.RecipeError):
            recipe.Opened(bad)

    def test_mixed_builds_refused(self):
        a = self.overlay("a", self.place_project(), self.layout_inputs())
        b = self.overlay("b", self.place_project(asset_name="Other"), self.layout_inputs())
        m = json.loads((b / "studio_overlay.json").read_text())
        (b / "studio_overlay.json").write_text(json.dumps(dict(m, build="switch")))
        with self.assertRaises(recipe.RecipeError):
            recipe.pack([a, b], self.tmp / "mixed.d3recipe")

    def test_private_hits(self):
        self.assertTrue(recipe.private_hits('{"a": "/home/someone/x"}'))
        self.assertTrue(recipe.private_hits('{"a": "C:\\\\Users\\\\x"}'))
        self.assertFalse(recipe.private_hits('{"a": "@input:body/layout.json"}'))


if __name__ == "__main__":
    unittest.main()
