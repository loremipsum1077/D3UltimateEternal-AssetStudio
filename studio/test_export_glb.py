"""Synthetic fixture for the packed-appearance-to-GLB path."""
import json
import struct
import unittest

from animation import HEADER, PERM_SIZE, translate
from export_glb import Glb, append_clip, export
from test_animation import make_clip


def fixture():
    bone, sub, skin, pal, verts, indices = 0x228, 0x328, 0x418, 0x480, 0x488, 0x500
    app = bytearray(HEADER + indices + 6)

    def put(at, fmt, *values):
        struct.pack_into("<" + fmt, app, HEADER+at, *values)

    put(-HEADER, "II", 0xDEADBEEF, 305)
    put(0, "I", 456)
    put(0x14, "III", 1, bone, 0x100)
    put(0x60, "III", 1, sub, 0xf0)
    put(bone, "I4xi", 0x12345678, -1)
    for offset in (0x94, 0xb4):
        put(bone+offset, "8f", 0, 0, 0, 1, 0, 0, 0, 1)
    put(sub, "I", (1<<15) | (1<<16))
    put(sub+0xb8, "II", skin, 0x68)
    put(sub+0xe4, "3f", 0.25, 0.25, 0.25)
    put(skin, "III", 1, pal, 4)
    put(skin+0x18, "I", 3)
    put(skin+0x28, "III", verts, 3*36, 3)
    put(skin+0x40, "II", indices, 6)
    for i, pos in enumerate(((0,0,0), (4,0,0), (0,4,0))):
        put(verts+i*36, "3h26xB", *pos, 255)
    put(indices, "3H", 0, 1, 2)
    clip = bytearray(make_clip())
    for off in (0xc0, 0xd0):
        table = len(clip)-HEADER
        clip.extend(bytes(16))
        struct.pack_into("<II", clip, HEADER+0x38+off, table, 16)
    return app, clip


def decode(raw):
    magic, version, size, json_size, kind = struct.unpack_from("<4sIII4s", raw)
    assert (magic, version, size, kind) == (b"glTF", 2, len(raw), b"JSON")
    doc = json.loads(raw[20:20+json_size])
    size, kind = struct.unpack_from("<I4s", raw, 20+json_size)
    assert size == doc["buffers"][0]["byteLength"] and kind == b"BIN\0"
    return doc, raw[28+json_size:]


class ExportTests(unittest.TestCase):
    def test_triangle_and_native_edit(self):
        app, clip = fixture()
        for change in (0, 3):
            with self.subTest(change=change):
                doc, binary = decode(export(app, translate(clip, 0, 0, (0, 0, change)), 0, 0))

                def first(accessor, fmt):
                    view = doc["accessors"][accessor]["bufferView"]
                    return struct.unpack_from("<"+fmt, binary, doc["bufferViews"][view]["byteOffset"])

                attrs = doc["meshes"][0]["primitives"][0]["attributes"]
                self.assertEqual(first(attrs["POSITION"], "9f"), (0,0,0,1,0,0,0,1,0))
                self.assertEqual(first(attrs["WEIGHTS_0"], "4B"), (255,0,0,0))
                anim = doc["animations"][0]
                pos = next(c for c in anim["channels"] if c["target"]["path"] == "translation")
                channel = anim["samplers"][pos["sampler"]]
                self.assertAlmostEqual(first(channel["input"], "2f")[1], 1/30)
                self.assertEqual(first(channel["output"], "3f"), (1,-2,11+change))

    def test_partial_clip_holds_unkeyed_joint_at_bind_transform(self):
        _, clip = fixture()
        g = Glb()
        q = (0, 0, 1, 0)
        append_clip(g, clip, 0, [0xDEADBEEF, 0x12345678],
                    [(q, (2, 3, 4), 2), ((0, 0, 0, 1), (0, 0, 0), 1)])
        anim = g.doc["animations"][0]
        for kind, fmt, expected in (("translation", "3f", (2, 3, 4)),
                                    ("rotation", "4f", q),
                                    ("scale", "3f", (2, 2, 2))):
            sampler = next(anim["samplers"][c["sampler"]] for c in anim["channels"]
                           if c["target"] == {"node": 0, "path": kind})
            acc = g.doc["accessors"][sampler["output"]]
            offset = g.doc["bufferViews"][acc["bufferView"]]["byteOffset"]
            values = list(struct.iter_unpack("<"+fmt, g.blob[offset:offset+acc["count"]*len(expected)*4]))
            self.assertEqual(values, [expected]*acc["count"])

    def test_rejects_mismatch_and_invalid_indices(self):
        app, clip = fixture()
        clip[HEADER+0x38+PERM_SIZE] ^= 1
        with self.assertRaisesRegex(ValueError, "different bone sets"):
            export(app, clip, 0, 0)
        app, clip = fixture()
        app[-2] = 3
        with self.assertRaisesRegex(ValueError, "triangle-list"):
            export(app, clip, 0, 0)
