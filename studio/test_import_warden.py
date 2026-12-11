"""Synthetic proof of authored corner packing and rejected invalid input."""
import struct
import unittest

from import_warden import pack_geometry, rgba_atlas, weight_bytes


class WardenPacking(unittest.TestCase):
    def test_deterministic_weight_rounding_and_joint_palette(self):
        j,w=weight_bytes([(5,.3),(2,.65),(1,.05)],{1:0,2:1,5:2})
        self.assertEqual(j,(1,2,0,0))
        self.assertEqual(w,(166,76,13,0))
        with self.assertRaisesRegex(ValueError,"distinct"):
            weight_bytes([(2,.4),(2,.6)],{2:0})

    def test_geometry_roundtrip_first_corner(self):
        rows=[(p,(0,0,1),(.25,.75),[(3,.8),(4,.2)])
              for p in [(1,2,-3),(4,2,-3),(1,7,6)]]
        doc=dict(bones=list("abcde"),vertices=rows,triangles=[[0,1,2]])
        pal,center,_,scale,vertices,indices=pack_geometry(doc,list("abcde"))
        self.assertEqual(pal,[3,4])
        self.assertEqual(struct.unpack("<3H",indices),(0,1,2))
        self.assertEqual(vertices[8:12],bytes((128,128,255,255)))
        self.assertEqual(vertices[28:36],bytes((0,1,0,0,204,51,0,0)))
        for i,(p,*_) in enumerate(rows):
            q=struct.unpack_from("<3h",vertices,i*36)
            for a,b,c,d in zip(p,q,center,scale):
                self.assertAlmostEqual(a,b*d+c,places=4)
        doc["triangles"]=[[0,1,4]]
        with self.assertRaisesRegex(ValueError,"triangle"):
            pack_geometry(doc,list("abcde"))

    def test_atlas_has_eight_authored_swatches(self):
        n=24
        image=rgba_atlas(n)
        self.assertEqual(len(image),n*n*4)
        mids={(3+6*x)+(6+12*y)*n for x in range(4) for y in range(2)}
        self.assertEqual(len({image[4*i:4*i+3] for i in mids}),8)
        self.assertTrue(all(x==255 for x in image[3::4]))
