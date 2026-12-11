"""Synthetic fixtures only; no game data required."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from animation import (HEADER, LAYOUT, PERM_SIZE, align, describe, import_track,
                       read_track, track_document, translate)


def make_clip(frame_count=30, code="B", keys=(0, 10), scalar=1):
    # File header -> one permutation -> one bone name -> one curve descriptor.
    names = 0x38 + PERM_SIZE
    table = align(names + 4, 8)
    track = table + 0x10
    data = bytearray(HEADER + track)
    struct.pack_into("<2I", data, 0, 0xDEADBEEF, LAYOUT)
    struct.pack_into("<I", data, HEADER, 123)
    struct.pack_into("<3I", data, HEADER + 0x18, 0x38, PERM_SIZE, 1)
    p = HEADER + 0x38
    struct.pack_into("<f", data, p + 0x48, 0.5)
    struct.pack_into("<3I", data, p + 0x78, 1, names, 4)
    struct.pack_into("<3I", data, p + 0xA8, frame_count, table, 0x10)
    struct.pack_into("<I", data, HEADER + names, 0x12345678)
    width = struct.calcsize("<" + code)
    packed = bytearray(struct.pack("<" + code + "B", len(keys), scalar))
    if len(keys) > 1:
        packed.extend(bytes(align(len(packed), 4) - len(packed)))
        packed.extend(struct.pack("<3f", 1, -1, 10))
    else:
        packed.extend(bytes(align(len(packed), width) - len(packed)))
    packed.extend(struct.pack(f"<{len(keys)}{code}", *keys))
    packed.extend(bytes(align(len(packed), scalar) - len(packed)))
    values = {1: ("B", (127, 0, 254)), 2: ("H", (32767, 0, 65534)),
              4: ("f", (0, -1, 1))}
    dtype, xyz = values[scalar]
    packed.extend(struct.pack(f"<{3 * len(keys)}{dtype}", *(xyz * len(keys))))
    struct.pack_into("<2I", data, HEADER + table, track, len(packed))
    return bytes(data + packed)


class NativeAnimationTests(unittest.TestCase):
    def test_all_frame_and_scalar_widths(self):
        for frames, code in [(30, "B"), (300, "H"), (70000, "I")]:
            for scalar in (1, 2, 4):
                with self.subTest(frames=frames, scalar=scalar):
                    data = make_clip(frames, code, (0, frames - 1), scalar)
                    meta, _, _ = describe(data, 0)
                    self.assertEqual(meta["bones"][0]["hash"], "12345678")
                    self.assertEqual(meta["frames_per_second"], 30)
                    desc, _, indices, values = read_track(data, 0, 0)
                    self.assertEqual(values[0], (1, -2, 11))
                    out = translate(data, 0, 0, (2, 4, -5))
                    self.assertEqual(read_track(out, 0, 0)[2:], (indices, [(3, 2, 6)] * 2))
                    self.assertEqual(out[:desc], data[:desc])
                    self.assertEqual(out[desc+8:len(data)], data[desc+8:])
                    self.assertEqual(translate(data, 0, 0, (2, 4, -5)), out)

    def test_switch_header_version(self):
        clip = bytearray(make_clip())
        struct.pack_into("<I", clip, 4, 129)
        self.assertEqual(describe(clip, 0)[0]["sno"], 123)
        struct.pack_into("<I", clip, 4, 128)
        with self.assertRaises(ValueError):
            describe(clip, 0)

    def test_constant_track(self):
        for frames, code in [(1, "B"), (300, "H"), (70000, "I")]:
            with self.subTest(frames=frames):
                data = make_clip(frames, code, (0,))
                self.assertEqual(read_track(translate(data, 0, 0, (0, 1, 0)), 0, 0)[3], [(0, 0, 1)])

    def test_import_edited_keys_and_reject_wrong_source(self):
        data = make_clip()
        doc = track_document(data, 0, 0)
        doc["frames"] = [0, 4, 29]
        doc["xyz"] = [[0, 0, 0], [1, 2, 3], [4, 5, 6]]
        out = import_track(data, 0, 0, doc)
        self.assertEqual(read_track(out, 0, 0)[2:],
                         ((0, 4, 29), [(0, 0, 0), (1, 2, 3), (4, 5, 6)]))
        with self.assertRaisesRegex(ValueError, "binding mismatch"):
            import_track(make_clip(scalar=2), 0, 0, doc)
        doc["frames"][2] = 30
        with self.assertRaisesRegex(ValueError, "within the clip"):
            import_track(data, 0, 0, doc)

    def test_cli_refuses_existing_output(self):
        script = Path(__file__).with_name("animation.py")
        with tempfile.TemporaryDirectory() as folder:
            src, dst = (Path(folder) / n for n in ("original.ani", "edited.ani"))
            src.write_bytes(make_clip())
            command = [sys.executable, str(script), str(src), "--bone", "0",
                       "--translate", "0", "0", "3", "--out", str(dst)]
            first = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(first.stdout)["written"]["first_xyz"], [1, -2, 14])
            before = dst.read_bytes()
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            self.assertEqual(dst.read_bytes(), before)

    def test_malformed_inputs(self):
        data = make_clip()
        with self.assertRaises(ValueError):
            read_track(data[:-1], 0, 0)
        with self.assertRaises(ValueError):
            read_track(make_clip(keys=(0, 30)), 0, 0)
        with self.assertRaises(ValueError):
            read_track(make_clip(keys=(3, 3)), 0, 0)
        with self.assertRaises(ValueError):
            read_track(data, 1, 0)
        with self.assertRaises(ValueError):
            translate(data, 0, 2, (0, 0, 0))
        with self.assertRaises(ValueError):
            translate(data, 0, 0, (0, float("inf"), 0))
        bad = bytearray(data)
        struct.pack_into("<I", bad, 4, 131)
        with self.assertRaises(ValueError):
            describe(bad, 0)


if __name__ == "__main__":
    unittest.main()
