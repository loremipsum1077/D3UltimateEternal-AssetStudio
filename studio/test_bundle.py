"""Asset-free tests for archive metadata, packed textures and GLB materials."""
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
import zlib

from actor_clips import animset
from animation import HEADER, PERM_SIZE, read_track, translate
from export_glb import Glb, uv
from materials import gltf_materials
from test_animation import make_clip
from textures import dds, level, to_png


class BundleTests(unittest.TestCase):
    def test_later_permutation_can_share_earlier_keys(self):
        src = make_clip()
        p = HEADER+0x38
        at = p+PERM_SIZE
        data = bytearray(src[:at]+src[p:at]+src[at:])
        struct.pack_into("<II",data,HEADER+0x1C,PERM_SIZE*2,2)
        for base in (p,at):
            for off in (0x7C,0xAC):
                ptr = struct.unpack_from("<I",data,base+off)[0]
                struct.pack_into("<I",data,base+off,ptr+PERM_SIZE)
        original = struct.unpack_from("<I",data,p+0xAC)[0]+HEADER
        key = struct.unpack_from("<I",data,original)[0]+PERM_SIZE
        struct.pack_into("<I",data,original,key)
        shared = translate(data,1,0,(0,0,3))
        self.assertEqual(read_track(shared,0,0)[3][0], (1,-2,11))
        self.assertEqual(read_track(shared,1,0)[3][0], (1,-2,14))
        later = len(data)-HEADER
        data.extend(data[original:original+16])
        struct.pack_into("<I",data,at+0xAC,later)
        self.assertEqual(read_track(data,1,0)[2:], read_track(data,0,0)[2:])
        edited = translate(data,1,0,(0,0,3))
        self.assertEqual(read_track(edited,0,0)[3][0], (1,-2,11))
        self.assertEqual(read_track(edited,1,0)[3][0], (1,-2,14))
        struct.pack_into("<II",data,HEADER+later,later,16)
        with self.assertRaisesRegex(ValueError,"overlaps animation metadata"):
            read_track(data,1,0)

    def test_rgba_texture_and_uv(self):
        off = 0x278
        pak = HEADER+off
        raw = bytearray(pak+0x200+512)
        struct.pack_into("<2I",raw,0,0xDEADBEEF,66)
        struct.pack_into("<I",raw,HEADER,77)
        struct.pack_into("<5I",raw,0x20,0,2,2,1,1)
        struct.pack_into("<2I",raw,0x40,off,len(raw)-pak)
        raw[pak:pak+4] = b"DFvN"
        hw = pak+0x34
        struct.pack_into("<6I",raw,hw+12,2,2,1,1,0x25,1)
        bh = hw+0x78
        struct.pack_into("<4sIQQ",raw,bh,b"HBvN",0x24,512,pak+0x200-bh)
        top,bottom = bytes(range(8)),bytes(range(10,18))
        raw[pak+0x200:pak+0x208] = top
        raw[pak+0x210:pak+0x218] = bottom
        self.assertEqual(level(raw,77),(0,2,2,top+bottom))
        png = to_png(raw,77)
        size = struct.unpack_from(">I",png,33)[0]
        self.assertEqual(zlib.decompress(png[41:41+size]),b"\0"+top+b"\0"+bottom)
        with self.assertRaises(ValueError):
            level(raw[:-32],77)
        self.assertEqual(len(dds(4,4,bytes(8),b"DXT1")),136)
        self.assertEqual(uv(struct.pack("<HH",0x8200,0x8100),0,64),(1,0.5))

    def test_animset_references(self):
        raw = bytearray(HEADER+0x1E0+28)
        struct.pack_into("<2I",raw,0,0xDEADBEEF,27)
        struct.pack_into("<I",raw,HEADER,55)
        struct.pack_into("<iII",raw,0x1C,-1,0x1E0,28)
        struct.pack_into("<7I",raw,HEADER+0x1E0,2,2,123,456,2,124,456)
        band = {"weapon":-1}
        self.assertEqual(animset(raw,55),(-1,{456:[dict(band,tag=123),dict(band,tag=124)]}))
        with self.assertRaises(ValueError):
            animset(raw,56)

    def test_material_variants_share_decoded_images(self):
        root = Path(".")
        d = bytearray(16+0x170)
        struct.pack_into("<I",d,16+0x168,3)
        fake = [(-1,{1:1}),(-1,{1:1}),(-1,{1:2,5:1})]
        with patch("materials.material", side_effect=fake), patch("materials.read_local", return_value=b"x"), \
                patch("materials.to_png", side_effect=lambda raw, sno, ffmpeg: bytes([sno])) as png:
            g=Glb()
            result=gltf_materials(g,root,d,1,0,"ffmpeg",True)
        self.assertEqual(result,{0:0,1:0,2:1})
        self.assertEqual(len(g.doc["images"]),2)
        self.assertEqual(png.call_count,2)


if __name__ == "__main__":
    unittest.main()
