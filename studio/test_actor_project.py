import math
import struct
import unittest

from actor_project import ActorProject, WARDEN
from native_warden import Rig
from actor_clips import animset
import animation as ani


class ActorProjectTests(unittest.TestCase):
    def test_different_projects_get_separate_typed_assets_and_game_config(self):
        p=ActorProject("CinderWisp",910420,.08,3.1,9.,1.5)
        self.assertTrue(set(WARDEN.entries).isdisjoint(p.entries))
        self.assertEqual(tuple(e[0] for e in p.entries),(1,9,44,6,6,8))
        self.assertEqual(p.encounter(),"D3_ASSET_STUDIO_ENCOUNTER_V1\n"
                         "AssetStudio_CinderWisp 910420 910424\n"
                         "0.080000 3.100000 9.000000 1.500000\n")
        rest=(0,0,0,1,0,0,0,1)
        clip=dict(name="Authored",fps=30,poses=[[rest],[rest],[rest]])
        rig=Rig(dict(joints=[dict(name="Custom",parent=None,rest=rest)],
                     idle=clip,slam=dict(clip,contact=1)),p)
        assets=rig.assets()
        aset=assets["AnimSet"][0][2]
        _,refs=animset(aset,p.base+5)
        self.assertEqual(set(refs),{p.base+3,p.base+4})
        for sno,_,data in assets["Anim"]:
            self.assertEqual(ani.describe(data,0)[0]["sno"],sno)
            self.assertEqual(struct.unpack_from("<i",data,ani.HEADER+0x14)[0],p.base+1)

    def test_reject_bad_names_ranges_and_non_finite_values(self):
        for kwargs in ({"name":"bad name"},{"name":"../data"},{"base":999995},
                       {"base":900002.25},{"damage":.41},{"radius":math.nan},
                       {"reach":math.inf},{"cooldown":.10}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):
                ActorProject(**kwargs)
