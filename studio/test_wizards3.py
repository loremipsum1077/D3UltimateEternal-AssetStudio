"""Phase 3's wizards (item, look, animation, sound) and their writers, on made-up data."""
import copy
import json
import math
import struct
import tempfile
import unittest
from pathlib import Path

import clip_writer as cw
import sound_writer as sw
from wizard import animation, item, shelves
from wizard.gamedata import gbid, name_field, row_name
from wizard.overlay import Overlay, Target, read_manifest


def temp():
    return Path(tempfile.mkdtemp(prefix="d3-studio-test-"))


class Rows(unittest.TestCase):
    def test_gbid_is_the_games_hash(self):
        # StringToGBID: h = h * 33 + c over the lower-cased name, as a signed 32-bit number.
        self.assertEqual(gbid("a"), 97)
        self.assertEqual(gbid("AB"), gbid("ab"))
        self.assertEqual(gbid("ab"), 97 * 33 + 98)
        h = 0
        for c in b"genericghelm"[:0] + b"generichelm":
            h = (h * 33 + c) & 0xFFFFFFFF
        self.assertEqual(gbid("GenericHelm"), h - (1 << 32) if h >= 1 << 31 else h)

    def test_row_names(self):
        field = name_field("AssetStudio_Test")
        self.assertEqual(row_name({"tHeader_szName": field}), "AssetStudio_Test")
        with self.assertRaises(ValueError):
            name_field("x" * 300)


class FakeData:
    """Just enough of GameData for the item writer's row work."""

    def __init__(self, rows):
        self.rows_by_name = rows

    def row(self, ref):
        r = self.rows_by_name[ref["name"]]
        return {"data": {}}, copy.deepcopy(r)


def attr(e, p, formula="06000000"):
    return {"eAttribute": e, "nParam": p, "pbAttributeFormula": {"hex": formula}}


class ItemRows(unittest.TestCase):
    def writer(self, inputs, stock):
        from wizard.project import Project
        p = Project("item")
        p.inputs.update(inputs)
        p.stock.update(stock)
        return item.ItemWriter(p, FakeData({
            "Plus Damage": {"ptAffixAttributes": [attr(10, -1, "aa"), attr(-1, -1)]},
            "Crit": {"ptAffixAttributes": [attr(20, 3, "bb")]},
        }), None, None)

    def test_affixes_join_the_stock_stats(self):
        w = self.writer({}, {"affix1": {"group": "GameBalance/Affixes", "sno": 1, "name": "Plus Damage"},
                             "affix2": {"group": "GameBalance/Affixes", "sno": 1, "name": "Crit"}})
        out = w.attributes([attr(10, -1, "11"), attr(30, -1, "22"), attr(-1, -1)])
        self.assertEqual([(a["eAttribute"], a["pbAttributeFormula"]["hex"]) for a in out],
                         [(10, "aa"), (30, "22"), (20, "bb")])

    def test_drops(self):
        w = self.writer({"asset_name": "Blade", "chance": 25}, {})
        mod = {"eDropType": 0, "snoSubTreasureClass": 5, "flChance": 1.0, "nWeight": 100,
               "snoCondition": -1, "gbidQualityClass": -1, "nItemLabel": -1, "nItemLabel2": -1,
               "nQuantity": 1, "nQuantityDelta": 0,
               "tSpecificItem": {"gbidItem": -1, "nNumAffixes": 0, "gbidAffixes": [-1] * 6}}
        base = {"root": "TreasureClass", "data": {"ptModifierList": [mod], "nModifierCount": 1,
                                                  "eChooseType": 0, "flNoDrop": .5}}
        doc = w.drops(base, 777)
        mods = doc["data"]["ptModifierList"]
        self.assertEqual(doc["data"]["eChooseType"], item.TCC_ALL_OF)
        self.assertEqual(doc["data"]["nModifierCount"], 2)
        self.assertEqual((mods[0]["eDropType"], mods[0]["snoSubTreasureClass"]), (item.LDT_TREASURECLASS, 777))
        self.assertEqual(mods[1]["eDropType"], item.LDT_ITEM)
        self.assertEqual(mods[1]["tSpecificItem"]["gbidItem"], gbid("AssetStudio_Blade"))
        self.assertAlmostEqual(mods[1]["flChance"], .25)
        self.assertEqual(base["data"]["nModifierCount"], 1, "the stock tree is left alone")


class Overlays(unittest.TestCase):
    def test_icons_and_include(self):
        folder = temp()
        a = Overlay(Target("switch"))
        a.add("Actor", 900000, b"actor", "AssetStudio_A")
        a.files["SoundBank/AssetStudio_A/0000.ogg"] = b"OggS"
        a.name(52008, "AssetStudio_A", "Ay", {"frFR": "Ah"})
        a.icon(-5, 900001, 0)
        a.write(folder / "a", manifest={"shelf": "look"})
        self.assertIn("0 4294967291 900001 0", (folder / "a" / "icons.txt").read_text())
        b = Overlay(Target("switch"))
        manifest = b.include(folder / "a")
        self.assertEqual(manifest["shelf"], "look")
        self.assertEqual(b.files["Actor/900000.acr"], b"actor")
        self.assertEqual(b.files["SoundBank/AssetStudio_A/0000.ogg"], b"OggS")
        self.assertEqual(b.icons[(0, 4294967291)], (900001, 0))
        b.write(folder / "b", manifest={"shelf": "item"})
        self.assertIn("Ah", (folder / "b" / "strings.frFR.txt").read_text())
        self.assertEqual(read_manifest(folder / "b")["shelf"], "item")


def quat(axis, angle):
    s = math.sin(angle / 2)
    return tuple(a * s for a in axis) + (math.cos(angle / 2),)


class FakeRig(cw.Rig):
    """Three bones in a chain, without an Appearance."""

    def __init__(self):
        self.hashes = [0x10, 0x20, 0x30]
        self.parents = [-1, 0, 1]
        self.local = [((0., 0., 0., 1.), (0., 0., 1.), 1.),
                      (quat((0, 0, 1), .3), (0., 0., 1.), 1.),
                      ((0., 0., 0., 1.), (1., 0., 0.), 1.)]
        from export_glb import compose
        self.model = []
        for local, p in zip(self.local, self.parents):
            self.model.append(compose(self.model[p], local) if p >= 0 else local)
        self.index = {h: i for i, h in enumerate(self.hashes)}


def flat(m):
    return [v for row in m for v in row]


class Clips(unittest.TestCase):
    def close(self, a, b, places=6):
        (q1, t1, s1), (q2, t2, s2) = a, b
        self.assertAlmostEqual(abs(sum(x * y for x, y in zip(q1, q2))), 1, places)
        for x, y in zip(t1, t2):
            self.assertAlmostEqual(x, y, places)
        self.assertAlmostEqual(s1, s2, places)

    def test_matrix_round_trip(self):
        prs = (quat((0.6, 0, 0.8), 1.1), (1., -2., 3.), 1.5)
        self.close(cw.to_prs(cw.to_matrix(prs)), prs)
        m = cw.to_matrix(prs)
        ident = cw.mul(m, cw.invert(m))
        for i in range(4):
            for j in range(4):
                self.assertAlmostEqual(ident[i][j], float(i == j), 9)

    def test_rest_reads_back_as_rest(self):
        """A scene whose bones are turned by some fixed correction (as Blender's importer turns
        them) still reads back the stock rest pose when nothing moves."""
        rig = FakeRig()
        fix = cw.to_matrix((quat((1, 0, 0), .7), (0., 0., 0.), 1.))
        rest = [flat(cw.mul(cw.to_matrix(m), fix)) for m in rig.model]
        doc = {"bones": [f"Bone_{h:08x}" for h in rig.hashes], "rest": rest, "frames": [rest, rest]}
        out = cw.poses(rig, doc)
        self.assertEqual(len(out), 2)
        for got, want in zip(out[1], rig.local):
            self.close(got, want)

    def test_a_turned_bone(self):
        """Turning the middle bone in world space turns it, and carries its child along."""
        rig = FakeRig()
        rest = [flat(cw.to_matrix(m)) for m in rig.model]
        turn = cw.to_matrix((quat((0, 1, 0), .5), (0., 0., 0.), 1.))
        pivot = cw.to_matrix(rig.model[1])
        moved = [cw.mul(cw.mul(pivot, cw.mul(turn, cw.invert(pivot))), cw.to_matrix(m)) for m in rig.model]
        frame = [rest[0], flat(moved[1]), flat(moved[2])]
        out = cw.poses(rig, {"bones": [f"Bone_{h:08x}" for h in rig.hashes], "rest": rest,
                             "frames": [frame]})[0]
        self.close(out[0], rig.local[0])
        from export_glb import compose
        self.close(out[1], compose(rig.local[1], ((quat((0, 1, 0), .5)), (0., 0., 0.), 1.)))
        self.close(out[2], rig.local[2])

    def test_other_armatures_refused(self):
        with self.assertRaises(ValueError):
            cw.poses(FakeRig(), {"bones": ["Spine"], "rest": [flat(cw.to_matrix(((0, 0, 0, 1), (0, 0, 0), 1)))],
                                 "frames": []})

    def test_events(self):
        stock = {"ptKeyedAttachments": [
            {"flKeyframeIndex": 4.0, "tTriggeredEvent": {"eType": 0, "snoname": {"snoGroup": 40, "snoHandle": 7}}}]}
        doc = {"data": {"ptPermutations": [{"ptKeyedAttachments": [], "nKeyedAttachmentCount": 0}]}}
        cw.events(doc, stock, True, [(2, 900001)], 9, scale=.5)
        perm = doc["data"]["ptPermutations"][0]
        self.assertEqual([(e["flKeyframeIndex"], e["tTriggeredEvent"]["snoname"]["snoHandle"])
                          for e in perm["ptKeyedAttachments"]], [(2.0, 7), (2.0, 900001)])
        self.assertEqual(perm["flContactKeyframe_0"], 9.0)
        cw.add_sound(doc, 1, 5, cw.sound_template(doc))
        self.assertEqual(perm["nKeyedAttachmentCount"], 3)
        self.assertEqual(perm["ptKeyedAttachments"][0]["flKeyframeIndex"], 1.0)

    def test_retime(self):
        frames = list(range(10))
        self.assertEqual(len(cw.retime(frames, 2)), 20)
        self.assertEqual(cw.retime(frames, .1), [0, 9])

    def test_swap_clip(self):
        aset = {"snoParentAnimSet": -1, "hTagMapAnimDefault": [{"type": 2, "tag": 1, "value": 5},
                                                                {"type": 2, "tag": 2, "value": 6},
                                                                {"type": 2, "tag": 3, "value": 5}]}
        self.assertEqual(animation.swap_clip(aset, 5, 900002), 2)
        self.assertEqual([e["value"] for e in aset["hTagMapAnimDefault"]], [900002, 6, 900002])


def ogg(channels, rate, frames):
    """A made-up Ogg file: a page with a Vorbis identification header and a last page whose
    granule position is the frame count (all ogg_info reads)."""
    ident = b"\x01vorbis" + struct.pack("<IBI", 0, channels, rate) + bytes(16)
    first = b"OggS" + bytes(23) + ident
    last = b"OggS\x00\x04" + struct.pack("<q", frames) + bytes(13)
    return first + last


class Sounds(unittest.TestCase):
    def test_comp_and_format(self):
        v = sw.comp_and_format(1, 44100)
        self.assertEqual((v >> 2) & 0x3FF, sw.VORBIS)
        self.assertEqual((v >> 12) & 0x3FF, sw.QUALITY)
        self.assertEqual(v >> 22, 8)
        self.assertEqual(sw.comp_and_format(2, 22050) >> 22, 10)
        with self.assertRaises(sw.SoundError):
            sw.comp_and_format(1, 48000)
        # The game's own: ADPCM in an FSB, quality 75, mono 44 kHz 16-bit.
        self.assertEqual(sw.comp_and_format(1, 44100, 7, 75), 0x204B01C)

    def test_ogg_info(self):
        self.assertEqual(sw.ogg_info(ogg(1, 44100, 26460)), (1, 44100, 26460))
        with self.assertRaises(sw.SoundError):
            sw.ogg_info(b"RIFF....")

    def test_bank_and_sound(self):
        data = ogg(2, 44100, 1000)
        bank = sw.bank_doc({"header": "00", "root": "SoundBank",
                            "data": {"ptSoundSamples": [{}] * 5, "nSoundSampleCount": 5, "dwPad": 0}},
                           [(sw.sample_hash("X"), data)])
        row = bank["data"]["ptSoundSamples"][0]
        self.assertEqual(bank["data"]["nSoundSampleCount"], 1)
        self.assertEqual((row["dwDecompressedSize"], row["dwSampleSize"]), (4000, len(data)))
        stock = {"root": "Sound", "data": {"nPermutationCount": 3, "ptPermutations": [
            {"snoSoundBank": 1, "dwSampleHash": 2, "dwWeight": 50, "flVolumeDBMin": -3.0,
             "flVolumeDBDelta": 1.0, "flPitchSemitonesMin": 0.0, "flPitchSemitonesDelta": 0.0}] * 3}}
        doc = sw.sound_doc(stock, 900016, 77, -6, 2)
        p = doc["data"]["ptPermutations"]
        self.assertEqual(len(p), 1)
        self.assertEqual((p[0]["snoSoundBank"], p[0]["dwSampleHash"], p[0]["flVolumeDBMin"]), (900016, 77, -6.0))
        self.assertEqual((p[0]["flPitchSemitonesMin"], p[0]["flPitchSemitonesDelta"]), (-1.0, 2.0))
        self.assertEqual(stock["data"]["nPermutationCount"], 3)
        self.assertEqual(sw.sample_path("AssetStudio_X"), "SoundBank/AssetStudio_X/0000.ogg")

    def test_ogg_taken_as_it_is(self):
        path = temp() / "a.ogg"
        path.write_bytes(ogg(1, 22050, 50))
        self.assertEqual(sw.encode(path), path.read_bytes())


class Percent(unittest.TestCase):
    def test_percent_is_a_byte(self):
        # TriggerConditions.bChance: DT_PERCENT is one unsigned byte (TypeExtensions.cpp). Read
        # as a float, 255 is a denormal, which Blender's Python flushes to zero: every event
        # written from Blender then had no chance of playing.
        import sno_types
        self.assertEqual(sno_types.BASIC["DT_PERCENT"], ("<B", 1))


class Defaults(unittest.TestCase):
    def test_later_defaults_follow_earlier_answers(self):
        from wizard.model import Field, Runner, Step, Wizard
        from wizard.project import Project
        wiz = Wizard("demo", "Demo", (
            Step("a", "A", (Field("base", "Base", "text", default="x"),)),
            Step("b", "B", (Field("derived", "Derived", "text", default=lambda ctx, v: v.get("base", "") + "!"),
                            Field("kept", "Kept", "text", default=lambda ctx, v: v.get("base", "") + "?")),
                 )), None, "")
        r = Runner(wiz, Project("demo"))
        r.fill_defaults()
        self.assertEqual(r.values["derived"], "x!")
        r.set("base", "y")
        r.set("kept", "mine")
        self.assertTrue(r.next())
        self.assertEqual(r.values["derived"], "y!", "an untouched default follows the new answer")
        self.assertEqual(r.values["kept"], "mine", "an answer of the user's stays")


class Wizards(unittest.TestCase):
    def test_fields_and_steps(self):
        for key in ("item", "look", "animation", "sound"):
            wiz = shelves.shelf(key).wizard
            self.assertIsNotNone(wiz, key)
            self.assertEqual(wiz.steps[-1].key, "review")
            keys = [f.key for f in wiz.fields]
            self.assertEqual(len(keys), len(set(keys)), key)
            self.assertIn("first_id", keys)


if __name__ == "__main__":
    unittest.main()
