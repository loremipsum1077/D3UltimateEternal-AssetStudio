"""Phase 4's writers (effects, powers) and wizards (monster attacks, skill), on made-up data."""
import copy
import struct
import unittest

import effect_writer as ew
import power_writer as pw
import sound_writer as sw
from test_wizards3 import ogg
from wizard import attacks, shelves, skill
from wizard.gamedata import _without_id
from wizard.project import Project


def const(tag, v):
    return {"type": 4, "tag": tag, **pw.formula(v)}


def power_doc(general=(), contact=()):
    return {"root": "Power", "data": {"bScripted": 0, "tPower": {
        "hGeneralTagMap": list(general), "hContactTagMap_0": list(contact),
        "hContactTagMap_1": None, "hContactTagMap_2": None, "hContactTagMap_3": None}}}


class Formulas(unittest.TestCase):
    def test_constant_round_trip(self):
        e = const(1, 2.5)
        self.assertEqual(pw.constant(e), 2.5)
        self.assertEqual(pw.formula_text(e), "2.5")
        self.assertEqual(len(bytes.fromhex(e["code"])), e["head"][7])

    def test_scaled_constant_stays_constant(self):
        self.assertAlmostEqual(pw.constant(pw.scaled(const(1, 2.0), 1.5)), 3.0)

    def test_scaled_formula_multiplies_at_the_end(self):
        code = struct.pack("<IfIfII", pw.OP_PUSH, 1.0, pw.OP_PUSH, 2.0, 11, pw.OP_END)
        e = {"type": 4, "tag": 9, "head": [0] * 8, "text": b"1 + 2\0".hex(), "code": code.hex()}
        out = pw.scaled(e, 3)
        new = bytes.fromhex(out["code"])
        self.assertEqual(new[:-16], code[:-4])
        self.assertEqual(struct.unpack("<IfII", new[-16:]), (pw.OP_PUSH, 3.0, pw.OP_MUL, pw.OP_END))
        self.assertEqual(pw.formula_text(out), "(1 + 2) * 3")
        self.assertEqual((out["head"][5], out["head"][7]), (len("(1 + 2) * 3") + 1, len(new)))
        with self.assertRaises(ValueError):
            pw.scaled(dict(e, code=code[:-4].hex() + "01000000"), 2)

    def test_script_formula_tags(self):
        # TAG_POWER_SCRIPT_FORMULA_0 is 266496; the tens step 256 and the units 16.
        self.assertEqual(pw.script_formula(0), 266496)
        self.assertEqual(pw.script_formula(1), 266512)
        self.assertEqual(pw.script_formula(10), 266752)
        self.assertEqual(pw.script_formula(23), 266496 + 512 + 48)
        self.assertEqual(len(set(pw.SCRIPT_FORMULA)), 40)


class Powers(unittest.TestCase):
    def test_tag_map(self):
        m = pw.TagMap([])
        m.set_formula(5, 2)
        m.set_int(6, 7)
        m.set_sno(7, 900000)
        self.assertEqual((m.value(5), m.value(6), m.value(7)), (2, 7, 900000))
        m.set_int(6, 8)
        self.assertEqual(len(m.entries), 3)
        self.assertTrue(m.scale(5, 2))
        self.assertFalse(m.scale(6, 2), "only formulas scale")
        self.assertEqual(m.value(5), 4)
        m.remove(5)
        self.assertNotIn(5, m)

    def test_edits(self):
        doc = power_doc([const(pw.ATTACK_RADIUS, 5), const(pw.ESCAPE_ATTACK_RADIUS, 6)],
                        [const(pw.DAMAGE_TAGS[0], 10), {"type": 0, "tag": pw.PAYLOAD_TYPE, "value": 2},
                         {"type": 2, "tag": pw.PROJECTILE_SNO, "value": 1}])
        p = pw.Power(doc)
        self.assertEqual(p.kind(), "ranged")
        p.set_range(20)
        p.set_cooldown(2.5)
        p.scale_damage(2)
        p.set_area(8)
        p.set_projectile(900001, 30)
        p.set_cost(12)
        p.set_contact_effect(900002)
        p.set_cast_effect(900003)
        p.set_icon([11, None, 13, 14, 15])
        g, c = p.general, p.contact(0)
        self.assertEqual((g.value(pw.ATTACK_RADIUS), g.value(pw.ESCAPE_ATTACK_RADIUS)), (20, 20))
        self.assertEqual((g.value(pw.COOLDOWN), g.value(pw.RESOURCE_COST)), (2.5, 12))
        self.assertEqual(c.value(pw.DAMAGE_TAGS[0]), 20)
        self.assertEqual(c.value(pw.PAYLOAD_PARAM_0), 8)
        self.assertEqual((c.value(pw.PROJECTILE_SNO), c.value(pw.PROJECTILE_SPEED)), (900001, 30))
        # The contact effect for male and female heroes and the alternate animation.
        self.assertEqual({c.value(t) for t in pw.CONTACT_EFFECT_TAGS}, {900002})
        self.assertEqual({c.value(t) for t in pw.CASTING_EFFECT_TAGS}, {900003})
        self.assertEqual([g.value(t) for t in pw.ICON_TAGS], [11, None, 13, 14, 15])
        p.set_cooldown(0)
        p.set_cost(0)
        self.assertNotIn(pw.COOLDOWN, g)
        self.assertNotIn(pw.RESOURCE_COST, g)
        self.assertEqual(doc["data"]["tPower"]["hContactTagMap_1"], None, "the stock tree is left alone")

    def test_plain_hit_gets_a_damage_scalar(self):
        p = pw.Power(power_doc())
        self.assertEqual(p.kind(), "melee")
        p.scale_damage(1.5)
        self.assertEqual(p.general.value(pw.BASE_DAMAGE_SCALAR), 1.5)

    def test_ai_state(self):
        state = {"data": {"arDecision": [{"arEntries": [
            {"snoPower": 7, "arCondition": [{"eCondition": pw.COND_HAS_TARGET, "snoPower": 7}]},
            {"snoPower": 8, "arCondition": [{"eCondition": pw.COND_NONE}]}]}]}}
        self.assertEqual(pw.replace_power(state, 7, 900010), 1)
        entries = state["data"]["arDecision"][0]["arEntries"]
        self.assertEqual((entries[0]["snoPower"], entries[0]["arCondition"][0]["snoPower"]), (900010, 900010))
        pw.limit_range(state, 900010, 15)
        cond = entries[0]["arCondition"][0]
        self.assertEqual((cond["eCondition"], cond["eConditionTargetType"]),
                         (pw.COND_TARGET_IN_RANGE, pw.TARGET_PRIMARY_ACTIVE_ENEMY))
        self.assertEqual(entries[1]["arCondition"][0]["eCondition"], pw.COND_NONE, "other powers keep theirs")


def path(*nodes):
    return [{"_0x0": {"nNodeCount": len(nodes)}, "_0x20": [dict(n) for n in nodes]}]


def particle():
    return {"root": "Particle", "data": {
        "dwFlags": 1,
        "pathParticleColor": path({"_0x0": [255, 0, 0, 255], "_0x4": [255, 0, 0, 255], "_0x8": 0.0},
                                  {"_0x0": [0, 0, 255, 0], "_0x4": [0, 0, 255, 0], "_0x8": 1.0}),
        "pathParticleScale": path({"_0x0": 1.0, "_0x4": 3.0, "_0x8": 0.0}, {"_0x0": 0.5, "_0x4": 0.5, "_0x8": 1.0}),
        "pathParticleDuration": path({"_0x0": 30, "_0x4": 90, "_0x8": 0.0}),
        "pathSystemSpawnRate": path({"_0x0": 0.5, "_0x4": 0.5, "_0x8": 0.0}),
        "tEmitterParams": {"pathRadius": path({"_0x0": 0.0, "_0x4": 2.0, "_0x8": 0.0})},
        "tUberMaterial": {"_0x58": [{"_0x0": 0}, {"_0x0": ew.TEXTURE_SLOT, "_0x8": {"_0x10": 47143}}]}}}


class Effects(unittest.TestCase):
    def test_hash_and_colours(self):
        self.assertEqual(ew.string_hash("Ab"), ew.string_hash("aB"))
        self.assertEqual(ew.string_hash("ab"), 97 * 33 + 98)
        self.assertEqual(ew.parse_colour("#ff8020"), [255, 128, 32, 255])
        self.assertEqual(ew.parse_colour("ff802010"), [255, 128, 32, 16])
        self.assertEqual(ew.colour_text([1, 2, 255, 0]), "0102ff")
        with self.assertRaises(ValueError):
            ew.parse_colour("red")

    def test_summary(self):
        s = ew.summary(particle())
        self.assertEqual((s["colour_start"], s["colour_end"]), ("ff0000", "0000ff"))
        self.assertEqual((s["size_start"], s["size_end"]), (2.0, 0.5))
        self.assertEqual((s["life"], s["rate"], s["radius"]), (1.0, 30.0, 2.0))
        self.assertEqual((s["loops"], s["texture"]), (True, 47143))

    def test_edit_particle(self):
        stock = particle()
        p = ew.edit_particle(stock, colour_start=[0, 255, 0, 255], size_start=4.0, life=2.0, rate=60,
                             radius=1.0, texture_sno=900001, loops=False)
        s = ew.summary(p)
        self.assertEqual((s["colour_start"], s["colour_end"]), ("00ff00", "0000ff"))
        self.assertEqual((s["size_start"], s["size_end"]), (4.0, 0.5))
        first = p["data"]["pathParticleScale"][0]["_0x20"][0]
        self.assertAlmostEqual(first["_0x4"] / first["_0x0"], 3.0, msg="a node keeps its spread")
        self.assertEqual((s["life"], s["rate"], s["radius"]), (2.0, 60.0, 1.0))
        self.assertEqual((s["loops"], s["texture"]), (False, 900001))
        self.assertEqual(ew.summary(stock)["life"], 1.0, "the stock tree is left alone")
        bare = particle()
        del bare["data"]["tEmitterParams"]
        with self.assertRaises(ValueError):
            ew.edit_particle(bare, radius=1.0)

    def test_light(self):
        state = {"pathColor": {"_0x0": {"nNodeCount": 1}, "_0x20": [{"_0x0": [1, 1, 1, 9], "_0x4": [1, 1, 1, 9]}]},
                 "pathRadius": {"_0x0": {"nNodeCount": 1}, "_0x20": [{"_0x0": 1.0, "_0x4": 2.0}]}}
        lt = ew.edit_light({"data": {"tStateA": state, "tStateB": None}}, colour=[10, 20, 30, 255], radius=4.0)
        a = lt["data"]["tStateA"]
        self.assertEqual(a["pathColor"]["_0x20"][0]["_0x0"], [10, 20, 30, 9])
        self.assertEqual(a["pathRadius"]["_0x20"][0]["_0x4"], 4.0)

    def test_group(self):
        template = {"root": "EffectGroup", "data": {"dwEffectFlags": 5, "ptEffects": [], "nEffectCount": 0,
                                                    "fPlayedBit": [1] * 16, "nMinToPick": 1}}
        g = ew.effect_group(template, [ew.event("particle", ew.GROUP_PARTICLE, 900000, "HP_chest"),
                                       ew.event("sound", ew.GROUP_SOUND, 900001)])
        self.assertEqual(ew.group_events(g), [("particle", ew.GROUP_PARTICLE, 900000), ("sound", ew.GROUP_SOUND, 900001)])
        self.assertEqual((g["data"]["nEffectCount"], g["data"]["nMinToPick"], g["data"]["fPlayedBit"]), (2, 0, [0] * 16))
        t = g["data"]["ptEffects"][0]["tMsgTriggeredEvents"]["tTriggerEvent"]
        self.assertEqual(t["tHardpointLinks"][0]["tHash"]["dwHash"], ew.string_hash("HP_chest"))
        self.assertEqual(template["data"]["nEffectCount"], 0)

    def test_simulate(self):
        s = dict(ew.summary(particle()), rate=30, life=0.5)
        a = ew.simulate(s, frames=30, fps=30)
        self.assertEqual(a, ew.simulate(s, frames=30, fps=30), "the same seed, the same picture")
        self.assertEqual(len(a), 30)
        p = a[0]
        self.assertEqual(len(p["pos"]), p["die"] - p["born"])
        self.assertLessEqual(p["die"] - p["born"], 15)
        self.assertEqual(p["colour"][0], [1.0, 0.0, 0.0])
        self.assertEqual(len(ew.simulate(dict(s, rate=1000), frames=30, limit=50)), 50)


def string_list(**texts):
    return {"data": {"arStrings": [{"hLabel": skill.label_hash(k), "szText": v} for k, v in texts.items()]}}


class FakeData:
    def __init__(self, docs):
        self.docs = docs

    def doc(self, group, key):
        return copy.deepcopy(self.docs[(group, key)])


class Skills(unittest.TestCase):
    def test_label_hash(self):
        # XHashKey<LPCSTR>: h * 33 + c over signed bytes, signed 32-bit.
        self.assertEqual(skill.label_hash("ab"), 97 * 33 + 98)
        self.assertEqual(skill.label_hash("é"), (0xC3 - 256) * 33 + (0xA9 - 256))
        self.assertLess(skill.label_hash("Wizard_MagicMissile_desc"), 1 << 31)

    def test_damage_formulas(self):
        text = ("Cast a bolt for {Script Formula 2}% weapon damage. Costs {Script Formula 5}.\n"
                "Deals {Script Formula 2} or {Script Formula 7} damage again.")
        self.assertEqual(skill.damage_formulas(text), [2, 7])
        self.assertEqual(skill.damage_formulas(""), [])

    def test_strings_and_rename(self):
        gd = FakeData({("StringList", "Powers"): string_list(Old_name="Magic Missile", Old_desc="A Magic Missile.")})
        self.assertEqual(skill.string(gd, "Powers", "Old_desc"), "A Magic Missile.")
        self.assertEqual(skill.string(gd, "Powers", "Nope", "-"), "-")

    def kit_writer(self):
        entries = [{"snoPower": 1, "nMasteryReq": 1, "fInitiallyGranted": 1, "bNew": 1, "nRuneAReq": 5,
                    "bRuneNew": [1] * 5},
                   {"snoPower": 2, "nMasteryReq": 3, "fInitiallyGranted": 0, "bNew": 0, "nRuneAReq": 9,
                    "bRuneNew": [0] * 5}]
        gd = FakeData({("SkillKit", "Wizard"): {"root": "SkillKit", "data": {"arActiveSkillEntries": entries}}})
        p = Project("skill")
        p.inputs.update(hero_class="Wizard", unlock_level=2, rune="A", rune_level=4, first_id=900000,
                        asset_name="Bolt")
        p.stock["start_from"] = {"group": "Power", "sno": 1, "name": "Old"}
        return skill.SkillWriter(p, gd, None)

    def test_skill_kit(self):
        w = self.kit_writer()
        kit = w.skill_kit(900000)
        e = kit["data"]["arActiveSkillEntries"]
        self.assertEqual([x["snoPower"] for x in e], [1, 900000, 2], "after the stock skill")
        self.assertEqual((e[1]["nMasteryReq"], e[1]["fInitiallyGranted"], e[1]["bNew"], e[1]["nRuneAReq"]),
                         (2, 0, 0, 4))
        self.assertEqual(e[0]["fInitiallyGranted"], 1, "the stock entry is left alone")
        self.assertEqual(w.planned(), [("Power", 900000, "AssetStudio_Bolt")])
        self.assertEqual(w.launch()["power"], 900000)

    def test_classes(self):
        self.assertEqual(len({c[0] for c in skill.CLASSES}), 7)
        self.assertEqual(shelves.WIZARDS["skill"], "skill")


class Attacks(unittest.TestCase):
    def test_contact_fields_are_shared(self):
        names = [f.key for f in attacks.CONTACT_FIELDS]
        self.assertEqual(names, ["effect_from", "attack_effect", "effect_overlay",
                                 "sound_from", "attack_sound", "sound_overlay"])

    def test_no_contact_group_without_picks(self):
        self.assertIsNone(attacks.contact_group(None, lambda k, d=None: d, {}, None))

    def test_stock_effect_and_sound(self):
        gd = FakeData({("EffectGroup", attacks.EFFECT_TEMPLATE): {"root": "EffectGroup", "data": {}}})
        answers = {"effect_from": "stock", "sound_from": "stock"}
        g = attacks.contact_group(gd, lambda k, d=None: answers.get(k, d),
                                  {"attack_effect": {"sno": 5}, "attack_sound": {"sno": 6}}, None)
        self.assertEqual(ew.group_events(g), [("group", ew.GROUP_EFFECTGROUP, 5), ("sound", ew.GROUP_SOUND, 6)])


class Fixes(unittest.TestCase):
    def test_id_in_padding_is_left_out(self):
        # A definition number with a zero low byte starts the root's padding run at 0x1.
        a = {"root": "SoundBank", "data": {"x": 1, "_pad": {"0x1": "bc0d00", "0x20": "ff"}}}
        b = {"root": "SoundBank", "data": {"x": 1, "_pad": {"0x0": "01020300", "0x20": "ff"}}}
        self.assertEqual(_without_id(a), _without_id(b))
        self.assertNotEqual(_without_id(a), _without_id({"root": "SoundBank", "data": {"x": 1}}))

    def test_new_bank_drops_stock_padding(self):
        bank = sw.bank_doc({"header": "00", "root": "SoundBank", "data": {"ptSoundSamples": [], "_pad": {"0x8": "aa"}}},
                           [(1, ogg(1, 44100, 10))])
        self.assertNotIn("_pad", bank["data"])


if __name__ == "__main__":
    unittest.main()
