"""The wizard framework and the Monster wizard's pure parts, on made-up data (no game files)."""
import ast
import json
import os
import sqlite3
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

import actor_rig
from wizard import browse, launch, monster, shelves, validate
from wizard.context import Context
from wizard.gamedata import GameData, same, set_id
from wizard.model import Field, Issue, Runner, Step, Wizard
from wizard.overlay import MANIFEST, Overlay, Target, read_manifest
from wizard.project import Project, ProjectError
from wizard.writer import Writer

HERE = Path(__file__).resolve().parent


def temp():
    """A temporary folder outside any Git checkout."""
    return Path(tempfile.mkdtemp(prefix="d3-studio-test-"))


class FakeLibrary:
    """Just the index tables a library has, with a few made-up files."""

    def __init__(self, rows, refs=()):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE snos (sno INTEGER, grp INTEGER, group_name TEXT, name TEXT, "
                        "listed TEXT, archive INTEGER, entry INTEGER, size INTEGER, localized INTEGER)")
        self.db.execute("CREATE TABLE refs (src INTEGER, dst INTEGER, dst_group INTEGER, field TEXT)")
        from wizard.gamedata import GROUP_NUMBER
        self.db.executemany("INSERT INTO snos VALUES (?, ?, ?, ?, '', 0, 0, 10, 0)",
                            [(s, GROUP_NUMBER[g], g, n) for g, s, n in rows])
        self.db.executemany("INSERT INTO refs VALUES (?, ?, 0, ?)", refs)
        self.platform = "switch"


ROWS = [("Actor", 100, "Ghoul_A"), ("Actor", 101, "Ghoul_B"), ("Monster", 200, "Ghoul_A"),
        ("TreasureClass", 300, "Normal"), ("Anim", 400, "Ghoul_A_walk"), ("Power", 500, "Ghoul_Bite")]


class Projects(unittest.TestCase):
    def test_round_trip(self):
        p = Project("monster", {"asset_name": "Ghoul", "health": 1.5},
                    {"start_from": {"group": "Actor", "sno": 100, "name": "Ghoul_A"}})
        path = temp() / "p.d3studio.json"
        p.save(path)
        q = Project.load(path)
        self.assertEqual(q.to_json(), p.to_json())
        self.assertEqual(json.loads(path.read_text())["format"], "d3-studio-project")

    def test_only_plain_values(self):
        with self.assertRaises(ProjectError):
            Project("monster", {"blob": {"bytes": "nope"}})
        with self.assertRaises(ProjectError):
            Project("monster", {"x": float("nan")})
        with self.assertRaises(ProjectError):
            Project("monster", {}, {"s": {"group": "Actor", "sno": 1, "data": "x"}})

    def test_versions(self):
        doc = Project("monster").to_json()
        with self.assertRaises(ProjectError):
            Project.from_json({**doc, "version": 99})
        with self.assertRaises(ProjectError):
            Project.from_json({**doc, "extra": 1})
        with self.assertRaises(ProjectError):
            Project.from_json({**doc, "format": "something else"})


TOY = Wizard("toy", "Toy", (
    Step("one", "One", (Field("name", "Name", "text", default="Thing",
                              check=lambda v, vals, ctx: validate.asset_name(v)),
                        Field("count", "Count", "int", default=lambda ctx, vals: len(vals["name"]),
                              minimum=1, maximum=10))),
    Step("two", "Two", (Field("kind", "Kind", "choice", choices=(("a", "A"), ("b", "B"))),
                        Field("extra", "Extra", "float", when=lambda vals: vals.get("kind") == "b",
                              minimum=0)),
         checks=(lambda vals, ctx: [Issue("b needs extra")] if vals.get("kind") == "b"
                 and not vals.get("extra") else [],)),
    Step("end", "End", ())))


class Runners(unittest.TestCase):
    def test_defaults_see_earlier_values(self):
        r = Runner(TOY, Project("toy"))
        r.fill_defaults()
        self.assertEqual(r.values["name"], "Thing")
        self.assertEqual(r.values["count"], 5)

    def test_next_back_and_checks(self):
        r = Runner(TOY, Project("toy"))
        r.fill_defaults()
        r.set("name", "9bad")
        self.assertFalse(r.next())
        self.assertEqual(r.issues[0].field, "name")
        r.set("name", "Good")
        self.assertTrue(r.next())
        self.assertFalse(r.next())          # kind is required
        r.set("kind", "b")
        self.assertFalse(r.next())          # the step's own check
        self.assertIn("extra", str(r.issues))
        r.set("extra", 2.0)
        self.assertTrue(r.next())
        self.assertTrue(r.last)
        self.assertTrue(r.back())
        self.assertEqual(r.step.key, "two")

    def test_hidden_fields_are_not_checked(self):
        r = Runner(TOY, Project("toy", {"name": "A", "count": 1, "kind": "a", "extra": -5}))
        self.assertEqual(r.validate_all(), [])

    def test_wrong_shelf_and_duplicate_keys(self):
        with self.assertRaises(ValueError):
            Runner(TOY, Project("monster"))
        with self.assertRaises(ValueError):
            Wizard("x", "X", (Step("a", "A", (Field("k", "K", "int"),)),
                              Step("b", "B", (Field("k", "K", "int"),))))

    def test_field_kinds(self):
        f = Field("n", "N", "int", minimum=2)
        self.assertEqual(f.validate(1, {}, None)[0].message, "at least 2")
        self.assertEqual(f.validate(1.5, {}, None)[0].message, "expected a whole number")
        s = Field("s", "S", "stock", group="Actor")
        self.assertTrue(s.validate({"group": "Power", "sno": 1}, {}, None))
        ctx = Context(GameData(FakeLibrary(ROWS), None))
        self.assertEqual(s.validate({"group": "Actor", "sno": 100}, {}, ctx), [])
        self.assertIn("not in this library", str(s.validate({"group": "Actor", "sno": 9}, {}, ctx)))
        with self.assertRaises(ValueError):
            Field("x", "X", "nonsense")


class Validation(unittest.TestCase):
    def test_names_and_ids(self):
        self.assertIsNone(validate.asset_name("CinderWisp"))
        self.assertTrue(validate.asset_name("Cinder Wisp"))
        self.assertTrue(validate.display_name("two\nlines"))
        self.assertIsNone(validate.id_block(validate.ID_MIN, 16))
        self.assertTrue(validate.id_block(validate.ID_MAX - 3, 16))
        self.assertTrue(validate.id_block(5393, 16))

    def test_limits(self):
        self.assertIsNone(validate.bone_count(34))
        self.assertTrue(validate.bone_count(35))
        self.assertIsNone(validate.texture_size(64, 64))
        self.assertTrue(validate.texture_size(64, 32))
        self.assertIsNone(validate.clip(50, 30, 31))
        self.assertTrue(validate.clip(50, 30, 50))
        self.assertTrue(validate.clip(300, 30))

    def test_enums_have_a_fallback(self):
        families = dict(validate.enum_choices("MF_"))
        self.assertTrue(families)
        self.assertTrue(all(k.isdigit() for k in families))

    def test_collisions(self):
        lib = FakeLibrary(ROWS)
        target = Target("switch")
        overlay = Overlay(target, GameData(lib, None))
        overlay.entries = [("Actor", 100, "New"), ("Actor", 910000, "Ghoul_B"), ("Actor", 910001, "Fresh")]
        found = [str(i) for i in overlay.issues()]
        self.assertEqual(len(found), 2)
        self.assertIn("Actor 100", found[0])
        self.assertIn("Ghoul_B", found[1])


class Overlays(unittest.TestCase):
    def test_switch_overlay(self):
        out = temp() / "overlay"
        o = Overlay(Target("switch"), GameData(FakeLibrary(ROWS), None))
        o.add("Actor", 910000, b"\xef\xbe\xad\xde" + bytes(28), "Studio_Thing")
        o.replace("StringList", 52021, b"strings", "enUS")
        o.text("thing.zone.txt", "title Thing\n")
        o.write(out, manifest={"launch": {"commands": ["level 20"]}})
        self.assertEqual((out / "Actor/910000.acr").read_bytes()[:4], b"\xef\xbe\xad\xde")
        self.assertTrue((out / "StringList/enUS/52021.stl").is_file())
        self.assertIn("1 910000 Studio_Thing", (out / "index.txt").read_text())
        m = read_manifest(out)
        self.assertEqual(m["files"], [{"group": "Actor", "sno": 910000, "name": "Studio_Thing"}])
        self.assertEqual(m["replaced"], ["StringList/enUS/52021.stl"])
        with self.assertRaises(ValueError):          # never over an existing folder
            o.write(out)

    def test_ps4_overlay_links_the_pack(self):
        root = temp()
        pack = root / "pack"
        (pack / "Actor").mkdir(parents=True)
        (pack / "Actor/1.acr").write_bytes(b"stock")
        (pack / "Anim").mkdir()
        (pack / "Anim/2.ani").write_bytes(b"stock")
        (pack / "index.txt").write_text("1 777 PackOnly\n")
        target = Target("ps4", pack)
        o = Overlay(target, GameData(FakeLibrary(ROWS), None))
        o.add("Actor", 910000, b"new", "Studio_Thing")
        out = root / "overlay"
        o.write(out)
        self.assertTrue((out / "Actor/1.acr").is_symlink())
        self.assertTrue((out / "Anim").is_symlink())
        self.assertFalse((out / "Actor/910000.acr").is_symlink())
        self.assertEqual((pack / "Actor/1.acr").read_bytes(), b"stock")
        self.assertEqual((out / "index.txt").read_text().splitlines(), ["1 777 PackOnly", "1 910000 Studio_Thing"])
        clash = Overlay(target, None)
        clash.entries = [("Actor", 777, "x"), ("Actor", 910001, "PackOnly")]
        self.assertEqual(len(clash.issues()), 2)
        with self.assertRaises(ValueError):
            Target("ps4")

    def test_refuses_git_checkouts(self):
        o = Overlay(Target("switch"))
        with self.assertRaises(ValueError):
            o.write(HERE / "not-here")


class GameDataChecks(unittest.TestCase):
    def test_same_and_ids(self):
        self.assertTrue(same({"a": [1.1, 2]}, {"a": [1.100000023841858, 2]}))
        self.assertFalse(same({"a": 1.1}, {"a": 1.2}))
        self.assertFalse(same({"a": True}, {"a": 1.0}))
        data = set_id(bytes(32), 910420)
        self.assertEqual(struct.unpack_from("<I", data, 16)[0], 910420)

    def test_lookups(self):
        gd = GameData(FakeLibrary(ROWS), None)
        self.assertTrue(gd.has_id("Actor", 100))
        self.assertFalse(gd.has_id("Monster", 100))
        self.assertTrue(gd.has_name("TreasureClass", "normal"))


class Browsing(unittest.TestCase):
    def test_entries_by_shelf(self):
        lib = FakeLibrary(ROWS)
        names = [r["name"] for r in browse.entries(lib, "monster", "Ghoul")]
        self.assertEqual(names, ["Ghoul_A", "Ghoul_A", "Ghoul_B"])
        self.assertEqual([r["group_name"] for r in browse.entries(lib, "skill")], ["Power"])
        self.assertEqual(len(browse.entries(lib, None, "", limit=2)), 2)

    def test_uses_and_used_by(self):
        lib = FakeLibrary(ROWS, refs=[(100, 200, "snoMonster"), (100, 400, "anim"), (101, 200, "snoMonster")])
        d = browse.details(lib, 200)
        self.assertEqual(d["shelf"], "monster")
        self.assertEqual([r[2] for r in d["used_by"]], [100, 101])
        self.assertEqual([r[3] for r in browse.details(lib, 100)["uses"]], ["anim", "snoMonster"])
        self.assertTrue(d["graph"])
        self.assertFalse(browse.details(FakeLibrary(ROWS), 100)["graph"])


class Shelves(unittest.TestCase):
    def test_every_shelf(self):
        keys = [s.key for s in shelves.shelves()]
        self.assertEqual(keys, ["monster", "item", "look", "animation", "sound", "effect", "skill", "place"])
        ready = [s.key for s in shelves.shelves() if s.ready]
        self.assertEqual(ready, ["monster", "item", "look", "animation", "sound", "effect", "skill", "place"])
        self.assertEqual(shelves.shelf_of_group("AnimTree"), "animation")
        self.assertEqual(shelves.shelf_of_group("TreasureClass"), "monster")
        self.assertIsNone(shelves.shelf_of_group("NoSuchGroup"))


class MonsterParts(unittest.TestCase):
    def test_hashes(self):
        self.assertEqual(monster.label_hash(""), 0)
        self.assertEqual(monster.label_hash("ab"), 97 * 33 + 98)
        self.assertLess(monster.label_hash("a" * 12), 2 ** 31)
        self.assertGreaterEqual(monster.label_hash("a" * 12), -2 ** 31)
        self.assertEqual(actor_rig.string_hash("HP_Aura"), actor_rig.string_hash("hp_aura"))

    def test_names_and_tags(self):
        self.assertEqual(monster.ident("cinder wisp!"), "CinderWisp")
        self.assertEqual(monster.ident("9 lives"), "M9Lives")
        self.assertEqual(monster.tag_kind(69648), "death")
        self.assertEqual(monster.tag_kind(69776), "attack")
        self.assertEqual(monster.tag_kind(69744), "walk")
        self.assertEqual(monster.tag_kind(69632), "idle")

    def test_zone(self):
        text = monster.zone_text("Hollow", "A1_trDun_Level04", "AssetStudio_Thing", 40, 1.5)
        self.assertIn("monster AssetStudio_Thing 40", text)
        self.assertIn("spawnlike A1_trDun_Level04", text)
        self.assertEqual(monster.zone_file("Thing"), "studio-thing")

    def test_steps_declared(self):
        w = monster.WIZARD
        self.assertEqual([s.key for s in w.steps], ["start", "body", "stats", "drops", "attacks", "zone", "review"])
        for kind, (action, end, contact) in monster.BODY["clips"].items():
            self.assertEqual(w.field(action).kind, "action")
            self.assertEqual(w.field(end).kind, "frame")
            if contact:
                self.assertEqual(w.field(contact).kind, "frame")

    def test_hardpoints(self):
        table = actor_rig.hardpoints((-1, -1, 0), (1, 1, 2))
        self.assertEqual(len(table), len(actor_rig.HARDPOINTS) * actor_rig.HARDPOINT_SIZE)
        names = {actor_rig.string_hash(n): n for n, _ in actor_rig.HARDPOINTS}
        for i in range(len(actor_rig.HARDPOINTS)):
            h, flag, bone, *prs = struct.unpack_from("<IIi7f", table, i * actor_rig.HARDPOINT_SIZE)
            self.assertIn(h, names)
            self.assertEqual((flag, bone), (0, -1))
            if names[h] == "HP_aura":
                self.assertGreater(prs[6], 2)       # above the mesh


class Launching(unittest.TestCase):
    def staged(self):
        out = temp() / "overlay"
        o = Overlay(Target("switch"))
        o.text("studio-thing.zone.txt", "title Thing\n")
        o.write(out, manifest={"launch": {"world": "W_D3Mod_Zone_1", "zones": {"studio-thing": ""},
                                          "commands": ["level 20", "spawn X normal 12 0"],
                                          "mods": {"hideout": "1"}}})
        return out

    def test_prepare_a_new_save(self):
        overlay = self.staged()
        save = temp() / "save"
        commands = launch.prepare(overlay, save)
        self.assertEqual(commands, ["level 20", "spawn X normal 12 0"])
        self.assertEqual((save / "mods.txt").read_text(), "hideout = 1\n")
        self.assertEqual((save / "zones/studio-thing.txt").read_text(), "title Thing\n")
        self.assertEqual(sorted(p.name for p in save.iterdir()), ["cheats", "mods.txt", "zones"])
        with self.assertRaises(ValueError):         # a test never reuses a save
            launch.prepare(overlay, save)
        with self.assertRaises(ValueError):
            launch.prepare(temp(), temp() / "s")    # not an overlay

    def test_environment_and_send(self):
        env = launch.environment("/o", "/s", "W_D3Mod_Zone_1", "monk")
        self.assertEqual((env["D3_LOAD_WORLD"], env["D3_CLASS"], env["D3_ASSET_STUDIO"]),
                         ("W_D3Mod_Zone_1", "monk", "1"))
        save = temp()
        self.assertFalse(launch.in_game(save))
        (save / "cheats").mkdir()
        (save / "cheats/status.json").write_text('{"in_game": true}')
        self.assertTrue(launch.in_game(save))
        launch.send(save, "level 20")
        self.assertEqual((save / "cheats/commands.txt").read_text(), "level 20\n")


class Writers(unittest.TestCase):
    def test_writer_interface(self):
        class Thing(Writer):
            shelf = "toy"

            def planned(self):
                return [("Actor", 910000, "Toy")]
        w = Thing(Project("toy"), GameData(FakeLibrary(ROWS), None), Target("switch"))
        self.assertEqual(w.issues(), [])
        self.assertEqual(w.launch()["commands"], [])
        with self.assertRaises(ValueError):
            Thing(Project("monster"), None, Target("switch"))


class BlenderAddon(unittest.TestCase):
    def test_addon_source(self):
        tree = ast.parse((HERE / "blender_studio.py").read_text())
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.assertIn("bl_info", names)
        out = temp() / "d3_studio.zip"
        import build_blender_addon
        import sys
        argv, sys.argv = sys.argv, ["build_blender_addon.py", str(out)]
        try:
            build_blender_addon.main()
        finally:
            sys.argv = argv
        with zipfile.ZipFile(out) as z:
            self.assertEqual(z.namelist(), ["d3_studio/__init__.py"])


if __name__ == "__main__":
    unittest.main()
