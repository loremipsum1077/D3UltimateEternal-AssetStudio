"""Asset-free checks for the PS4 preview metadata reader."""
import struct
import unittest

from preview_bindings import hardpoint, label_hash, particle


class PreviewBindingsTests(unittest.TestCase):
    def test_hardpoint_hash_and_native_model_transform(self):
        label = "HP_Example"
        code = label_hash(label)
        body = bytearray(16+0x350)
        def put(offset, fmt, *values):
            struct.pack_into("<"+fmt, body, 16+offset, *values)
        put(-16, "II", 0xDEADBEEF, 305)
        put(0, "I", 123)
        put(0x14, "III", 1, 0x228, 0x100)
        put(0xb8, "III", 1, 0x328, 40)
        put(0x228, "I", 0x12345678)
        put(0x228+0x54, "8f", 0,0,0,1,-2,0,0,1)
        put(0x328, "IIi7f", code,0,0,0,0,0,1,4,5,6)
        result = hardpoint(body, 123, label.lower())
        self.assertEqual(result["bone"], "Bone_12345678")
        self.assertEqual(result["position"], [4,5,6])
        self.assertEqual(result["bone_model_inverse"], (0,0,0,1,-2,0,0,1))
        with self.assertRaisesRegex(ValueError,"missing"):
            hardpoint(body, 123, "absent")

    def test_same_header_different_particle_body(self):
        mock = bytearray(16+0x2B0+48)
        struct.pack_into("<II", mock, 0, 0xDEADBEEF, 192)
        struct.pack_into("<I", mock, 16, 123)
        struct.pack_into("<II", mock, 16+0x118, 0x2B0, 48)
        pos=16+0x290
        staged=mock[:pos]+bytes(16)+mock[pos:]
        struct.pack_into("<I", staged, 16+0x118, 0x2C0)
        self.assertEqual(mock[:16],staged[:16])
        self.assertEqual(particle(mock,123,"archive"),particle(staged,123,"staged"))
        with self.assertRaisesRegex(ValueError,"overlaps"):
            particle(mock,123,"staged")
        with self.assertRaisesRegex(ValueError,"provenance"):
            particle(mock,123,"auto")
