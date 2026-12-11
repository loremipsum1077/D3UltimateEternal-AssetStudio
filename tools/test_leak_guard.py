"""The leak guard refuses planted game-like files and passes ordinary source."""
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from leak_guard import problems


class LeakGuardTests(unittest.TestCase):
    def check(self, name, data):
        return problems(Path(name), data, set())

    def test_refuses_sno_header_even_renamed(self):
        self.assertTrue(self.check("notes.txt", struct.pack("<I", 0xDEADBEEF) + b"\0" * 64))

    def test_refuses_game_and_export_extensions(self):
        for name in ("Appearance/123.app", "clip.ani", "Common.cpk", "actor.glb", "scene.blend", "atlas.png"):
            self.assertTrue(self.check(name, b"x"), name)

    def test_refuses_archives_and_outputs_by_bytes(self):
        for head in (b"\xd4\xc3\xb2\xa1", b"glTF", b"BLENDER", b"DDS ", b"OggS", b"PK\x03\x04"):
            self.assertTrue(self.check("data", head + b"\0" * 32), head)

    def test_refuses_key_like_constants_in_source(self):
        self.assertTrue(self.check("reader.py", b"KEY = 0x" + b"0123456789abcdef\n"))

    def test_refuses_large_files(self):
        self.assertTrue(self.check("big.txt", b"a" * (600 * 1024)))

    def test_passes_ordinary_source(self):
        self.assertEqual(self.check("studio/thing.py", b"import struct\nMAGIC = 0xDEADBEEF\n"), [])


if __name__ == "__main__":
    unittest.main()
