"""The shared writers (textures, material templates, names, ID registry), on made-up data."""
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import numpy as np

import material_writer as mw
import names
import texture_writer as tw
from wizard import validate
from wizard.context import Context
from wizard.overlay import Overlay, Target
from wizard.registry import Registry, RegistryError, project_key


def temp():
    return Path(tempfile.mkdtemp(prefix="d3-studio-test-"))


def picture(h, w, seed=1):
    return np.random.default_rng(seed).integers(0, 256, (h, w, 4), dtype=np.uint8)


class Textures(unittest.TestCase):
    def test_layouts_decode_back(self):
        for h, w in ((4, 4), (64, 64), (32, 128), (256, 16)):
            img = picture(h, w)
            for layout in tw.LAYOUTS:
                data = tw.make(910600, img, layout)
                self.assertEqual(struct.unpack_from("<I", data, 0x10)[0], 910600)
                self.assertTrue(np.array_equal(tw.decode(data, layout), img), (h, w, layout))

    def test_frames(self):
        frames = [(0x1234, 0.0, 0.0, 1.0, 1.0), (7, 0.0, 0.0, 0.5, 0.5)]
        data = tw.make(910601, picture(32, 32), "switch", frames)
        self.assertEqual([tuple(round(x, 3) for x in f) for f in tw.frames_of(data)], frames)

    def test_sizes_refused(self):
        for h, w in ((3, 4), (48, 64), (4096, 4)):
            with self.assertRaises(tw.TextureError):
                tw.make(1, np.zeros((h, w, 4), np.uint8))

    def test_mips_halve(self):
        levels = tw.mips(np.full((16, 8, 4), 200, np.uint8))
        self.assertEqual([lv.shape[:2] for lv in levels], [(16, 8), (8, 4), (4, 2), (2, 1), (1, 1)])
        self.assertTrue(all((lv == 200).all() for lv in levels))

    def test_png_round_trip(self):
        img = picture(20, 12, 3)
        self.assertTrue(np.array_equal(tw.read_png(tw.write_png(img)), img))

    def test_png_every_filter(self):
        """A PNG whose rows use each of the five filters decodes to the right pixels."""
        rng = np.random.default_rng(5)
        img = rng.integers(0, 256, (10, 7, 3), dtype=np.uint8)
        bpp, raw, prev = 3, b"", np.zeros(7 * 3, np.int32)
        for y in range(10):
            row = img[y].reshape(-1).astype(np.int32)
            kind = y % 5
            out = np.zeros_like(row)
            for i in range(len(row)):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                if kind == 0:
                    p = 0
                elif kind == 1:
                    p = a
                elif kind == 2:
                    p = b
                elif kind == 3:
                    p = (a + b) // 2
                else:
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    p = a if pa <= pb and pa <= pc else b if pb <= pc else c
                out[i] = (row[i] - p) % 256
            raw += bytes([kind]) + bytes(out.astype(np.uint8))
            prev = row

        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 7, 10, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
        got = tw.read_png(png)
        self.assertTrue(np.array_equal(got[..., :3], img))
        self.assertTrue((got[..., 3] == 255).all())


def appearance(looks):
    """A made-up Appearance: one material whose looks are [(master, {slot: sno})]."""
    d = bytearray(0x400)
    struct.pack_into("<I", d, 0, 0xDEADBEEF)
    struct.pack_into("<I", d, 0x10, 5000)
    struct.pack_into("<I", d, mw.LOOKS, len(looks))

    def append(payload):
        at = len(d) - mw.HEADER
        d.extend(payload)
        return at, len(payload)
    look_blobs = []
    for master, slots in looks:
        entries = b"".join(struct.pack("<I20xi4x", s, sno) for s, sno in slots.items())
        look_blobs.append((master, append(entries)))
    looks_bytes = bytearray()
    for master, (at, size) in look_blobs:
        lk = bytearray(mw.LOOK_SIZE)
        struct.pack_into("<2I", lk, mw.UBER_TEXTURES, at, size)
        struct.pack_into("<i", lk, mw.MASTER, master)
        looks_bytes += lk
    at, size = append(bytes(looks_bytes))
    entry = struct.pack("<I4x2I8x", 0xABCD, at, size)
    at, size = append(entry)
    struct.pack_into("<2I", d, mw.MATERIALS, at, size)
    return bytes(d)


def master_material(sno, slots):
    d = bytearray(0x200)
    struct.pack_into("<I", d, 0, 0xDEADBEEF)
    struct.pack_into("<I", d, 0x10, sno)
    entries = b"".join(struct.pack("<I20xi4x", s, t) for s, t in slots.items())
    at = len(d) - mw.HEADER
    d.extend(entries)
    struct.pack_into("<2I", d, mw.MASTER_TEXTURES, at, len(entries))
    return bytes(d)


class Materials(unittest.TestCase):
    def test_own_list(self):
        app = appearance([(-1, {1: 100, 3: 101}), (-1, {1: 200})])
        self.assertEqual([(e["look"], e["own"]) for e in mw.looks(app)],
                         [(0, {1: 100, 3: 101}), (1, {1: 200})])
        out, copies = mw.replace(app, {100: 910700}, None, None, look=0)
        self.assertEqual(copies, {})
        self.assertEqual(mw.textures_of(out, 0, None), {910700: [1], 101: [3]})
        self.assertEqual(mw.textures_of(out, 1, None), {200: [1]})

    def test_master_copied(self):
        stock = {77: master_material(77, {1: 300, 5: 301})}
        app = appearance([(77, {2: 50}), (77, {})])
        out, copies = mw.replace(app, {300: 910701}, stock.__getitem__, lambda s: 910702, look=0)
        self.assertEqual(list(copies), [910702])
        self.assertEqual(mw.master_slots(copies[910702]), {1: 910701, 5: 301})
        self.assertEqual(mw.master_slots(stock[77]), {1: 300, 5: 301})   # stock untouched
        read = lambda s: copies.get(s) or stock[s]
        self.assertEqual(mw.textures_of(out, 0, read), {910701: [1], 301: [5], 50: [2]})
        self.assertEqual(mw.textures_of(out, 1, read), {300: [1], 301: [5]})

    def test_unused_master_not_copied(self):
        stock = {77: master_material(77, {1: 300})}
        app = appearance([(77, {2: 50})])
        out, copies = mw.replace(app, {50: 910703}, stock.__getitem__, lambda s: 910704)
        self.assertEqual(copies, {})
        self.assertEqual(mw.textures_of(out, 0, stock.__getitem__), {300: [1], 910703: [2]})

    def test_nothing_to_swap(self):
        with self.assertRaises(mw.MaterialError):
            mw.replace(appearance([(-1, {1: 100})]), {999: 1}, None, None)


class Names(unittest.TestCase):
    def test_files(self):
        n = names.Names()
        n.add(52021, "AssetStudio_Wisp", "Cinder\tWisp", {"frFR": "Feu follet"})
        files = n.files()
        self.assertEqual(files["strings.txt"], "52021\tAssetStudio_Wisp\tCinder\\tWisp\n")
        self.assertEqual(names.read(files["strings.frFR.txt"]), {(52021, "AssetStudio_Wisp"): "Feu follet"})
        self.assertEqual(names.read(files["strings.txt"]), {(52021, "AssetStudio_Wisp"): "Cinder\tWisp"})

    def test_escapes(self):
        for text in ("a\\b", "two\nlines", "tab\there", "plain"):
            self.assertEqual(names.unescape(names.escape(text)), text)

    def test_translations(self):
        self.assertEqual(names.parse_translations("frFR=Nom; deDE = Name"), {"frFR": "Nom", "deDE": "Name"})
        self.assertEqual(names.parse_translations(""), {})
        for bad in ("french=Nom", "frFR", "frFR="):
            with self.assertRaises(ValueError):
                names.parse_translations(bad)
        self.assertIsNone(validate.translations("esMX=Nombre"))
        self.assertIsNotNone(validate.translations("es=Nombre"))

    def test_bad_entries(self):
        n = names.Names()
        for label, text in (("", "x"), ("a\tb", "x"), ("ok", "  ")):
            with self.assertRaises(ValueError):
                n.add(1, label, text)

    def test_overlay_writes_strings(self):
        o = Overlay(Target("switch"))
        o.name(52021, "AssetStudio_Wisp", "Cinder Wisp", {"deDE": "Glutirrlicht"})
        out = o.write(temp() / "overlay")
        self.assertEqual((out / "strings.txt").read_text(), "52021\tAssetStudio_Wisp\tCinder Wisp\n")
        self.assertIn("Glutirrlicht", (out / "strings.deDE.txt").read_text(encoding="utf-8"))

    def test_ps4_pack_strings_not_linked(self):
        pack = temp() / "pack"
        pack.mkdir()
        (pack / "index.txt").write_text("")
        (pack / "strings.txt").write_text("1\told\tpack's\n")
        o = Overlay(Target("ps4", pack))
        o.name(2, "new", "ours")
        out = o.write(temp() / "overlay")
        self.assertFalse((out / "strings.txt").is_symlink())
        self.assertEqual((out / "strings.txt").read_text(), "2\tnew\tours\n")
        self.assertEqual((pack / "strings.txt").read_text(), "1\told\tpack's\n")


class Registry_(unittest.TestCase):
    def test_claims_and_clashes(self):
        folder = temp()
        r = Registry(folder)
        a, b = project_key(folder / "a.d3studio.json"), project_key(folder / "b.d3studio.json")
        self.assertEqual(r.next_free(16, a), validate.ID_MIN)
        r.claim(a, "monster", "A", 900000, 16)
        r.save()
        r = Registry(folder)
        self.assertEqual(r.next_free(16, a), 900000)          # its own block
        self.assertEqual(r.next_free(16, b), 900016)
        self.assertIn("A (900000-900015)", r.issue(900010, 16, b))
        self.assertIsNone(r.issue(900010, 16, a))
        with self.assertRaises(RegistryError):
            r.claim(b, "item", "B", 900008, 4)
        r.claim(b, "item", "B", 900016, 4)
        r.claim(a, "monster", "A", 900032, 16)                 # moved: the old block is free
        self.assertEqual(r.next_free(16, project_key(name="C")), 900000)

    def test_taken_skipped(self):
        r = Registry(temp())
        self.assertEqual(r.next_free(4, "x", taken=lambda s: s < 900040), 900048)

    def test_rename(self):
        r = Registry(temp())
        r.claim(project_key(name="Wisp"), "monster", "Wisp", 900000, 16)
        r.rename(project_key(name="Wisp"), "/w/wisp.json")
        self.assertEqual(r.block("/w/wisp.json")["first"], 900000)

    def test_field(self):
        folder = temp()
        r = Registry(folder)
        r.claim("other", "monster", "Other", 900000, 16)
        ctx = Context(registry=r, project_key="mine")
        f = validate.first_id(16)
        self.assertEqual(f.default_for(ctx, {}), 900016)
        self.assertEqual(f.default_for(None, {}), 910400)
        self.assertIn("Other", str(f.validate(900000, {}, ctx)))
        self.assertEqual(f.validate(900016, {}, ctx), [])
        self.assertEqual(f.validate(900000, {}, Context()), [])

    def test_wrong_file(self):
        folder = temp()
        (folder / "id_registry.json").write_text('{"format": "something"}')
        with self.assertRaises(RegistryError):
            Registry(folder)


if __name__ == "__main__":
    unittest.main()
