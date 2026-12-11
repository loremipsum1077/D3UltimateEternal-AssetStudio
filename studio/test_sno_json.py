"""SNO <-> JSON on small made-up type tables and files (no game data)."""
import json
import struct
import tempfile
import unittest
from pathlib import Path

import sno_json
import sno_types

PTR64 = sno_types.TDF_XPTR64 | 1   # 0x21, as the game's pointer fields have


def field(type_, offset, aux="DT_NULL", ser=0, flags=1, count=-1):
    return {"name": "", "type": type_, "offset": offset, "flags": flags, "aux": aux,
            "ser": ser, "count": count, "used": 0, "raw": []}


def end(size):
    return {"name": None, "type": "DT_NULL", "offset": size, "flags": 0, "aux": "DT_NULL",
            "ser": 0, "count": -1, "used": 0, "raw": []}


# Thing (the group's file): 12-byte SNO header, then
#   0x0c int, 0x10 float, 0x14 sno, 0x18 SerializeData + 0x20 Elem array,
#   0x28 SerializeData + 0x30 tag map, 0x38 SerializeData + 0x40 C string,
#   0x48 char[8], 0x50 int[2] fixed, 0x58 SerializeData (a block of its own), size 0x60
# Elem: 0x0 int, 0x8 SerializeData + 0x10 int array, size 0x18
TABLES = {
    "Thing@0x1": {"name": "Thing", "version": 1, "fields": [
        field("DT_INT", 0x0c), field("DT_FLOAT", 0x10), field("DT_SNO", 0x14),
        field("SerializeData", 0x18, flags=0), field("DT_VARIABLEARRAY", 0x20, "Elem", ser=-8, flags=PTR64),
        field("SerializeData", 0x28, flags=0), field("DT_TAGMAP", 0x30, ser=-8, flags=PTR64),
        field("SerializeData", 0x38, flags=0), field("DT_CSTRING", 0x40, "DT_BYTE", ser=-8, flags=PTR64),
        field("DT_CHARARRAY", 0x48, count=8), field("DT_FIXEDARRAY", 0x50, "DT_INT", count=2),
        field("SerializeData", 0x58, flags=0), end(0x60)]},
    "Elem@0x2": {"name": "Elem", "version": 0, "fields": [
        field("DT_INT", 0x0), field("SerializeData", 0x8, flags=0),
        field("DT_VARIABLEARRAY", 0x10, "DT_INT", ser=-8, flags=PTR64), end(0x18)]},
}

DECOMP = '''
static const TypeDescriptorField Thing_Fields[13] = {
    TypeDescriptorField("", DT_INT, offsetof(ThingDefinition, dwFlags), NULL, 1),
    TypeDescriptorField("", DT_FLOAT, offsetof(ThingDefinition, flScale), NULL, 1),
    FilterTypeDescriptorField("", DT_SNO, offsetof(ThingDefinition, snoOther), "", 1, 0, -1),
    TypeDescriptorField("", DT_SERIALIZEDATA, offsetof(ThingDefinition, serElems), NULL, 0),
    VariableArrayTypeDescriptorField("", DT_ELEM, offsetof(ThingDefinition, ptElems), 0x21,
                                     -8),
    TypeDescriptorField("", DT_SERIALIZEDATA, offsetof(ThingDefinition, serTagMap), NULL, 0),
    TagMapTypeDescriptorField("", offsetof(ThingDefinition, hTagMap), 0x21, -8, 0x10000),
    TypeDescriptorField("", DT_SERIALIZEDATA, offsetof(ThingDefinition, serNote), NULL, 0),
    CStringTypeDescriptorField("", offsetof(ThingDefinition, szNote), 0x21, -8),
    TypeDescriptorField("", DT_CHARARRAY, offsetof(ThingDefinition, szTag), NULL, 1),
    FixedArrayTypeDescriptorField("", DT_INT, offsetof(ThingDefinition, arPair), NULL, 1, 2, 0),
    TypeDescriptorField("", DT_SERIALIZEDATA, offsetof(ThingDefinition, serBlob), NULL, 0),
    TypeDescriptorField(NULL, DT_NULL, sizeof(ThingDefinition), NULL, 0),
};
ComplexTypeDescriptor TypeDescriptor_ThingDefinition("Thing", 1, Thing_Fields, 13, NULL, 0x80, NULL, NULL, NULL, NULL);
'''


def tables(folder, decomp=False):
    path = Path(folder) / "types277.json"
    path.write_text(json.dumps(TABLES))
    if decomp:
        src = Path(folder) / "decomp" / "src" / "X"
        src.mkdir(parents=True)
        (src / "Thing.cpp").write_text(DECOMP)
        return sno_types.Types(path, decomp=Path(folder) / "decomp")
    return sno_types.Types(path, decomp=False)


def sample_doc():
    return {
        "header": "00112233" + "00" * 12, "root": "Thing",
        "data": {
            "_0xc": 7, "_0x10": 1.5, "_0x14": 4242,
            "_0x20": [{"_0x0": 1, "_0x10": [10, 11, 12]}, {"_0x0": 2, "_0x10": []}],
            "_0x30": [{"type": 0, "tag": 100, "value": 5}, {"type": 2, "tag": 101, "value": 4242},
                      {"type": 1, "tag": 102, "value": 0.25}],
            "_0x40": "hello", "_0x48": "abc", "_0x50": [3, 4],
            "_0x58": {"b64": "AQIDBA=="},
            "_pad": {"0x0": "2a"},
        },
    }


class SnoJson(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = tables(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_then_read(self):
        doc = sample_doc()
        data = sno_json.write(self.t, doc)
        back = sno_json.read(self.t, data, self.t.root("Thing"))
        self.assertEqual(back["data"], doc["data"])
        self.assertEqual(sno_json.write(self.t, json.loads(json.dumps(back))), data)

    def test_layout_rule(self):
        data = sno_json.write(self.t, sample_doc())
        b = sno_json.BASE
        # SNO id kept in the structure's padding
        self.assertEqual(struct.unpack_from("<i", data, b)[0], 42)
        # The element array comes first, right after the 0x60-byte structure, 8-aligned
        off, size = struct.unpack_from("<2I", data, b + 0x18)
        self.assertEqual((off, size), (0x60, 2 * 0x18))
        # then the first element's own array (depth first), before the tag map
        e_off, e_size = struct.unpack_from("<2I", data, b + off + 0x8)
        self.assertEqual((e_off, e_size), (0x90, 12))
        t_off, t_size = struct.unpack_from("<2I", data, b + 0x28)
        self.assertEqual(t_off, 0x9c)           # 4-aligned
        self.assertEqual(t_size, 4 + 3 * 12)
        s_off, s_size = struct.unpack_from("<2I", data, b + 0x38)
        self.assertEqual(s_off % 8, 0)
        self.assertEqual(data[b + s_off:b + s_off + s_size], b"hello\0")
        blob_off, blob_size = struct.unpack_from("<2I", data, b + 0x58)
        self.assertEqual(blob_off % 16, 0)
        self.assertEqual(data[b + blob_off:b + blob_off + blob_size], b"\1\2\3\4")
        # the second element's empty array has no place
        self.assertEqual(struct.unpack_from("<2I", data, b + off + 0x18 + 0x8), (0, 0))

    def test_identical_blocks_shared(self):
        doc = sample_doc()
        doc["data"]["_0x20"][1]["_0x10"] = [10, 11, 12]
        data = sno_json.write(self.t, doc)
        b = sno_json.BASE
        off = struct.unpack_from("<I", data, b + 0x18)[0]
        first = struct.unpack_from("<2I", data, b + off + 0x8)
        second = struct.unpack_from("<2I", data, b + off + 0x18 + 0x8)
        self.assertEqual(first, second)
        unshared = sno_json.write(self.t, doc, merge=False)
        self.assertGreaterEqual(len(unshared), len(data) + 12)

    def test_file_layout_kept_and_dropped(self):
        data = bytearray(sno_json.write(self.t, sample_doc()))
        # Move the C string 8 bytes further, as another tool might have laid it out.
        b = sno_json.BASE
        s_off, s_size = struct.unpack_from("<2I", data, b + 0x38)
        text = bytes(data[b + s_off:b + s_off + s_size])
        data[b + s_off:b + s_off + s_size] = bytes(s_size)
        data += bytes(8 if b + s_off + 8 + s_size > len(data) else 0)
        data[b + s_off + 8:b + s_off + 8 + s_size] = text
        struct.pack_into("<I", data, b + 0x38, s_off + 8)
        data = bytes(data)
        doc = sno_json.read(self.t, data, self.t.root("Thing"))
        self.assertEqual(sno_json.write(self.t, doc), data)
        # A block that changed size: laid out again by the rule.
        doc["data"]["_0x40"] = "a longer note"
        again = sno_json.read(self.t, sno_json.write(self.t, doc), self.t.root("Thing"))
        self.assertEqual(again["data"]["_0x40"], "a longer note")

    def test_unexplained_bytes_kept(self):
        data = bytearray(sno_json.write(self.t, sample_doc()))
        data[sno_json.BASE + 0x5c] = 0x77     # the block of its own now runs past the file
        data = bytes(data)
        with self.assertRaises(sno_json.FormatError):
            sno_json.read(self.t, data, self.t.root("Thing"))
        data = bytearray(sno_json.write(self.t, sample_doc()))
        data += b"\0\0\x09\0"                  # a tail after the last block
        doc = sno_json.read(self.t, bytes(data), self.t.root("Thing"))
        self.assertIn("_tail", doc)
        self.assertEqual(sno_json.write(self.t, doc), bytes(data))

    def test_nan_kept_bit_for_bit(self):
        doc = sample_doc()
        data = bytearray(sno_json.write(self.t, doc))
        struct.pack_into("<I", data, sno_json.BASE + 0x10, 0x7FC00123)
        back = sno_json.read(self.t, bytes(data), self.t.root("Thing"))
        self.assertEqual(back["data"]["_0x10"], {"bits": "2301c07f"})
        self.assertEqual(sno_json.write(self.t, json.loads(json.dumps(back))), bytes(data))

    def test_references(self):
        data = sno_json.write(self.t, sample_doc())
        refs = sno_json.references(self.t, data, self.t.root("Thing"))
        self.assertEqual(sorted(refs), [(4242, "_0x14"), (4242, "_0x30[101]")])

    def test_decomp_names(self):
        with tempfile.TemporaryDirectory() as d:
            t = tables(d, decomp=True)
            names = [f["name"] for f in t.get(t.root("Thing"))["fields"]]
            self.assertEqual(names[:3], ["dwFlags", "flScale", "snoOther"])
            self.assertIn("ptElems", names)
            self.assertIn("serBlob", names)

    def test_same_name_types(self):
        with tempfile.TemporaryDirectory() as d:
            two = dict(TABLES)
            two["Thing@0x3"] = {"name": "Thing", "version": 0,
                                "fields": [field("DT_INT", 0), end(4)]}
            path = Path(d) / "types277.json"
            path.write_text(json.dumps(two))
            t = sno_types.Types(path, decomp=False)
            self.assertEqual(t.root("Thing"), "Thing@0x1")


if __name__ == "__main__":
    unittest.main()
