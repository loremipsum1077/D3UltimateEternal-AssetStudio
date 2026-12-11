"""The copy finder, the index, textures and sounds, on small made-up files (no game data)."""
import os
import sqlite3
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import numpy as np

import game_copy
import json
import library_index
import platform_layout
import recomp_tools
import sound_wav
import texture_png


def toc(groups):
    """A CoreTOC.dat: {group: [(sno, name)]}."""
    counts, offsets, body = [0] * 70, [0] * 70, b""
    for g in range(70):
        rows = groups.get(g, [])
        offsets[g] = len(body)
        counts[g] = len(rows)
        names = b""
        entries = b""
        for sno, name in rows:
            entries += struct.pack("<iiI", g, sno, len(names))
            names += name.encode() + b"\0"
        body += entries + names
    return struct.pack("<70I", *counts) + struct.pack("<70I", *offsets) + struct.pack("<70I", *counts) \
        + struct.pack("<I", 999) + body


class CopyFinder(unittest.TestCase):
    def test_alphanum(self):
        names = ["Patch2_6_9", "Patch2_6_10", "Patch2_6_7a", "Patch2_6_7", "Patch2_7_0"]
        self.assertEqual(sorted(names, key=game_copy.alphanum_key),
                         ["Patch2_6_7", "Patch2_6_7a", "Patch2_6_9", "Patch2_6_10", "Patch2_7_0"])

    def test_read_toc(self):
        rows = game_copy.read_toc(toc({1: [(5, "Thing_A"), (6, "Thing_B")], 44: [(9, "a_tex")]}))
        self.assertEqual(rows, [(1, 5, "Thing_A"), (1, 6, "Thing_B"), (44, 9, "a_tex")])

    def make(self, root, *paths):
        for p in paths:
            path = Path(root, p)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"")

    def test_switch_romfs(self):
        with tempfile.TemporaryDirectory() as d:
            self.make(d, "romfs/CPKs/CoreCommon.cpk", "romfs/CPKs/Common.cpk", "romfs/CPKs/enUS_Common.cpk",
                      "romfs/CPKs/deDE_Common.cpk", "romfs/Update/CPKs/Patch2_6_10.cpk",
                      "romfs/Update/CPKs/Patch2_6_9.cpk", "romfs/Update/CPKs/enUS_Patch2_6_9.cpk")
            self.assertEqual(game_copy.detect(d)[0], "switch")
            copy = game_copy.open_copy(d)
            self.assertEqual([a.label for a in copy.archives],
                             ["Common.cpk", "CoreCommon.cpk", "enUS_Common.cpk", "Patch2_6_9.cpk",
                              "enUS_Patch2_6_9.cpk", "Patch2_6_10.cpk"])
            self.assertEqual([a.kind for a in copy.archives],
                             ["base", "base", "language", "patch", "patch-language", "patch"])

    def test_ps4_folder(self):
        with tempfile.TemporaryDirectory() as d:
            self.make(d, "CUSA/CPKs/CoreCommon.cpk", "CUSA/sce_sys/param.sfo", "CUSA/eboot.bin")
            platform, folders = game_copy.detect(os.path.join(d, "CUSA"))
            self.assertEqual(platform, "ps4")
            self.assertEqual(folders, [os.path.join(d, "CUSA")])

    def test_nothing_there(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                game_copy.detect(d)


class PlatformLayout(unittest.TestCase):
    def test_ps4_particle_gains_and_loses_the_quad_block(self):
        raw = [0] * 16
        types = {"Particle@0x1": {"name": "Particle", "version": 0, "fields": [
            {"type": "DT_VARIABLEARRAY", "aux": "DT_BYTE", "offset": 0x2a0, "ser": 8, "raw": raw},
            {"type": "DT_NULL", "aux": "DT_NULL", "offset": 0x2c0, "raw": raw}]}}
        ps4 = bytearray(16 + 0x2b0) + b"abcde"
        struct.pack_into("<2I", ps4, 0, 0xDEADBEEF, platform_layout.PARTICLE_PS4)
        struct.pack_into("<2I", ps4, 16 + 0x298, 0x2b0, 5)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "types277.json")
            Path(path).write_text(json.dumps(types))
            common, conversion = platform_layout.to_common("Particle", bytes(ps4), path)
            self.assertEqual(conversion, "ps4-particle")
            self.assertEqual(len(common), len(ps4) + 16)
            self.assertEqual(struct.unpack_from("<2I", common, 16 + 0x2a8), (0x2c0, 5))
            self.assertEqual(platform_layout.from_common(common, conversion, path), bytes(ps4))
            self.assertEqual(platform_layout.to_common("Actor", bytes(ps4), path), (bytes(ps4), None))


class Index(unittest.TestCase):
    def test_refuses_git_checkouts(self):
        with self.assertRaises(ValueError):
            library_index.outside_git(Path(__file__).parent / "out")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(library_index.outside_git(d), Path(d).resolve())

    def test_find(self):
        with tempfile.TemporaryDirectory() as d:
            db = sqlite3.connect(Path(d) / "index.sqlite")
            db.executescript(library_index.SCHEMA)
            db.executemany("INSERT INTO meta VALUES (?, ?)", [("platform", "switch")])
            db.executemany("INSERT INTO snos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
                (5, 1, "Actor", "Thing_A", "CoreTOC", None, None, None, 0),
                (6, 9, "Appearance", "Thing_A", "CoreTOC", None, None, None, 0),
                (7, 8, "AnimSet", "Other", "CoreTOC", None, None, None, 0)])
            db.commit()
            db.close()
            lib = library_index.Library(d)
            self.assertEqual(lib.find(7)["name"], "Other")
            self.assertEqual(lib.find("other")["sno"], 7)
            self.assertEqual(lib.find("Thing_A", "Appearance")["sno"], 6)
            self.assertEqual(lib.find("Actor/Thing_A")["sno"], 5)
            with self.assertRaises(KeyError):
                lib.find("Thing_A")
            self.assertEqual(lib.name_of(6), "Appearance/Thing_A")
            lib.close()


class Textures(unittest.TestCase):
    def test_bc1(self):
        # One block: colour 0 pure red, colour 1 pure blue, all pixels index 0 except the last (1).
        block = struct.pack("<HHI", 0xF800, 0x001F, 1 << 30)
        img = texture_png.decode(9, block, 4, 4)
        self.assertEqual(img.shape, (4, 4, 4))
        self.assertEqual(tuple(img[0, 0]), (255, 0, 0, 255))
        self.assertEqual(tuple(img[3, 3]), (0, 0, 255, 255))

    def test_bc1_transparent(self):
        block = struct.pack("<HHI", 0x001F, 0xF800, 0xFFFFFFFF)   # c0 <= c1: index 3 is clear
        self.assertEqual(tuple(texture_png.decode(10, block, 4, 4)[1, 1]), (0, 0, 0, 0))

    def test_bc3_alpha(self):
        alpha = bytes([255, 0]) + bytes(6)                          # every index 0: alpha 255
        colour = struct.pack("<HHI", 0x07E0, 0x07E0, 0)
        img = texture_png.decode(12, alpha + colour, 4, 4)
        self.assertEqual(tuple(img[2, 2]), (0, 255, 0, 255))

    def test_deswizzle_inverts_recomp_swizzle(self):
        recomp_tools.use("port10")
        import texture
        rng = np.random.default_rng(1)
        for row_bytes, rows in ((128, 32), (256, 64), (64, 8), (512, 128)):
            plain = rng.integers(0, 255, row_bytes * rows, np.uint8).tobytes()
            tiled = texture.swizzle(plain, row_bytes, rows)
            bh = texture._block_height(rows)
            self.assertEqual(texture_png.deswizzle(tiled, row_bytes, rows, bh), plain)

    def test_png(self):
        img = np.zeros((2, 3, 4), np.uint8)
        img[1, 2] = (1, 2, 3, 4)
        data = texture_png.png(img)
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        w, h = struct.unpack_from(">2I", data, 16)
        self.assertEqual((w, h), (3, 2))
        idat = data.index(b"IDAT")
        size = struct.unpack_from(">I", data, idat - 4)[0]
        rows = zlib.decompress(data[idat + 4:idat + 4 + size])
        self.assertEqual(rows[-4:], bytes([1, 2, 3, 4]))


class Sounds(unittest.TestCase):
    def test_fadpcm_silence_and_step(self):
        block = struct.pack("<IIhh", 0, 0, 0, 0) + bytes(128)
        self.assertEqual(sound_wav.fadpcm(block, 1, 256), bytes(512))
        # predictor 0, scale 0: each nibble n gives (n << 28) >> 22 >> 6 = n (for n < 8)
        block = struct.pack("<IIhh", 0, 0, 0, 0) + bytes([0x21]) + bytes(127)
        pcm = struct.unpack("<256h", sound_wav.fadpcm(block, 1, 256))
        self.assertEqual(pcm[:3], (1, 2, 0))

    def test_wav_header(self):
        w = sound_wav.wav(b"\1\0\2\0", 1, 22050)
        self.assertEqual(w[:4], b"RIFF")
        self.assertEqual(struct.unpack_from("<HHI", w, 20), (1, 1, 22050))
        self.assertEqual(w[-4:], b"\1\0\2\0")

    def test_ogg_pages(self):
        ogg = sound_wav.fsb_vorbis_ogg(struct.pack("<H", 3) + b"abc", 1, 44100, 10, b"\x05vorbis")
        pages = ogg.split(b"OggS")[1:]
        self.assertEqual(len(pages), 4)
        self.assertEqual(struct.unpack_from("<q", b"OggS" + pages[-1], 6)[0], 10)


if __name__ == "__main__":
    unittest.main()
