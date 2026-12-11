"""Asset-free tests for the new hierarchy and packed animation format."""
import math
import struct
import unittest

from actor_clips import animset
import animation as ani
from export_glb import compose, curve, sample
from native_warden import IDLE, SLAM, SET, Rig, make_set, native_clip


ROOT=(0,0,0,1,0,0,0,1)
BELL=(0,0,0,1,0,0,2,1)
TILT=(0,math.sin(.35),0,math.cos(.35),.3,0,2,1)


class NativeWarden(unittest.TestCase):
    def setUp(self):
        self.rig=Rig({"joints":[dict(name="BW_Root",parent=None,rest=ROOT),
                                dict(name="BW_Bell",parent="BW_Root",rest=BELL)]})

    def test_hierarchy_builds_inverse_bind_pose(self):
        a=compose(self.rig.model[1],self.rig.inv[1])
        self.assertEqual(a,((0,0,0,1),(0,0,0),1))
        with self.assertRaisesRegex(ValueError,"parents"):
            Rig({"joints":[dict(name="BW_Bell",parent="BW_Root",rest=BELL),
                           dict(name="BW_Root",parent=None,rest=ROOT)]})

    def test_animset_references_only_distinct_authored_clips(self):
        parent,refs=animset(make_set({69632:IDLE,69776:SLAM}),SET)
        self.assertEqual(parent,-1)
        self.assertEqual({i:r[0]["tag"] for i,r in refs.items()},{IDLE:69632,SLAM:69776})

    def test_animation_roundtrip_with_isolated_bell_joint_and_contact(self):
        doc=dict(name="Test slam",fps=30,poses=[[ROOT,BELL],[ROOT,TILT],[ROOT,BELL]],contact=1)
        native=native_clip(SLAM,doc,self.rig.hashes,False)
        info,_,_=ani.describe(native,0)
        p,floor=ani.permutation(native,0)
        self.assertEqual(info["frames_per_second"],30)
        self.assertEqual(ani.uint(native,ani.HEADER+0x10),0)
        self.assertEqual(struct.unpack_from("<f",native,p+0xe0)[0],1)
        rot,_=ani.block(native,p+0xc0,floor)
        key,q=curve(native,rot+16,3,floor,True)
        self.assertEqual(key,(0,1,2))
        self.assertAlmostEqual(sample(key,q,1,True)[1],TILT[1],places=4)
        self.assertEqual(curve(native,rot,3,floor,True)[1],[(0,0,0,1)]*3)
        self.assertAlmostEqual(ani.read_track(native,0,1)[3][1][0],.3,places=6)
        doc["contact"]=3
        with self.assertRaisesRegex(ValueError,"short clip"):
            native_clip(SLAM,doc,self.rig.hashes,False)
