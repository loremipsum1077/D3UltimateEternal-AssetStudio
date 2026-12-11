"""Write an authored rig, AnimSet and Blender-sampled clips in the native format.

The only art template is the local Appearance's packed geometry and material
layout. The new skeleton has no donor joints or ragdoll data; its hardpoints (where the game
puts damage numbers, auras, curses and effects) are placed from the mesh's bounds.
"""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import struct
import zlib

from actor_project import ActorProject, WARDEN
import actor_clips
import animation as ani
from export_glb import compose, curve, rotate, unit
from actor_body import APP, HEADER, append_section, build

IDLE, SLAM, SET = 910310, 910311, 910312
IDENTITY = ((0.,0.,0.,1.), (0.,0.,0.), 1.)


def inverse(prs):
    q,t,s=prs
    iq=(-q[0],-q[1],-q[2],q[3])
    return iq,rotate(iq,tuple(-v/s for v in t)),1/s


def transform(values):
    if len(values)!=8 or not all(math.isfinite(v) and abs(v)<10000 for v in values) or not .001<=values[-1]<=10:
        raise ValueError("invalid rig transform")
    return unit(values[:4]),tuple(values[4:7]),values[7]


def bone_hash(name):
    # Authored private identifiers; use the same deterministic value in
    # BoneStructure and AnimPermutation. No stock hardpoints target these.
    return zlib.crc32(name.encode("ascii"))


def string_hash(name):
    """The game's case-blind name hash (StringHashI): h = h*33 + c, lower case."""
    h=0
    for c in name.lower().encode("ascii"):
        h=(h*33+c)&0xFFFFFFFF
    return h


# Hardpoints every actor is asked for. The game takes the last one when a name is missing, and
# crashes on an appearance with none (a damage number over a monster asks for HP_aura). Each
# is (name, where): the fraction of the way along the bounds in x, y and z (0 low, 1 high),
# with z above 1 standing above the mesh.
HARDPOINTS=(("Default",(.5,.5,0)),("HP_head",(.5,.5,.9)),("HP_mouth",(.6,.5,.85)),
            ("HP_chest",(.6,.5,.65)),("HP_centroid",(.5,.5,.5)),("HP_center",(.5,.5,.5)),
            ("HP_pelvis",(.5,.5,.4)),("HP_leftHand",(.5,1,.5)),("HP_rightHand",(.5,0,.5)),
            ("HP_leftFoot",(.5,.75,0)),("HP_rightFoot",(.5,.25,0)),("HP_light",(.5,.5,.7)),
            ("HP_Explosion",(.5,.5,.5)),("HP_curse",(.5,.5,1.1)),("HP_aura",(.5,.5,1.15)))
HARDPOINT_SIZE=0x28


def hardpoints(low, high):
    out=bytearray()
    for name,where in HARDPOINTS:
        at=[lo+(hi-lo)*f for lo,hi,f in zip(low,high,where)]
        out+=struct.pack("<IIi7f",string_hash(name),0,-1,0,0,0,1,*at)
    return bytes(out)


def descriptor(out, at, payload):
    struct.pack_into("<2I",out,at,*append_section(out,payload))


def records(out, sizes):
    starts=[]
    for size in sizes:
        off,_=append_section(out,bytes(size))
        starts.append(off+HEADER)
    return starts


def native_clip(sno, clip, hashes, loop, app=APP):
    poses=clip["poses"]
    n=len(hashes)
    frames=len(poses)
    fps=clip["fps"]
    contact=clip.get("contact",-1)
    name=clip["name"].encode("ascii")
    if (not 2<=frames<256 or not 1<=fps<=60 or len(name)>=68 or
            (not loop and not 0<=contact<frames-1) or any(len(p)!=n for p in poses)):
        raise ValueError("invalid or unsupported short clip")
    data=bytearray(HEADER+0x38)
    struct.pack_into("<II",data,0,0xDEADBEEF,130)
    struct.pack_into("<Ii",data,HEADER,sno,0)
    # AnimationDefinition::PlaybackMode uses 2 for looping clips, 0 for normal.
    struct.pack_into("<Ii",data,HEADER+0x10,2 if loop else 0,app)
    p,=records(data,[0x168])
    struct.pack_into("<III",data,HEADER+0x18,p-HEADER,0x168,1)
    data[p+4:p+4+len(name)] = name
    struct.pack_into("<f",data,p+0x48,fps/60)
    struct.pack_into("<I4f",data,p+0x64,100,1,0,1,1)
    struct.pack_into("<I",data,p+0x78,n)
    struct.pack_into("<I",data,p+0xa8,frames)
    struct.pack_into("<4f",data,p+0xe0,contact,0,0,0)
    struct.pack_into("<f",data,p+0x120,-1)
    struct.pack_into("<i",data,p+0x154,-1)
    descriptor(data,p+0x7c,struct.pack(f"<{n}I",*hashes))
    table=records(data,[n*16]*3)
    for at,pos in zip((0xac,0xc0,0xd0),table):
        struct.pack_into("<2I",data,p+at,pos-HEADER,n*16)
    for j,keys in enumerate(zip(*poses)):
        prss=[transform(v) for v in keys]
        trans=[t for q,t,s in prss]
        qs=[]
        for q,t,s in prss:
            if qs and sum(x*y for x,y in zip(q,qs[-1]))<0:
                q=tuple(-x for x in q)
            qs.append(q)
        qkeys=bytearray([frames,*range(frames)])
        qkeys.extend(bytes(len(qkeys)%2))
        qkeys.extend(b"".join(struct.pack("<4h",*(round(x*32767) for x in q)) for q in qs))
        scale=bytearray([frames,4,*range(frames)])
        scale.extend(bytes(-len(scale)%4))
        scale.extend(struct.pack(f"<{frames}f",*(s for q,t,s in prss)))
        descriptor(data,table[0]+j*16,ani.encode_track("B",list(range(frames)),trans))
        descriptor(data,table[1]+j*16,qkeys)
        descriptor(data,table[2]+j*16,scale)
    info,_,_=ani.describe(data,0)
    _,floor=ani.permutation(data,0)
    for j in range(n):
        indices,values=curve(data,table[1]+j*16,frames,floor,True)
        if len(indices)!=frames or any(abs(sum(a*b for a,b in zip(q,transform(poses[f][j])[0])))<.999999
                                      for f,q in zip(indices,values)):
            raise ValueError("rotation readback differs from Blender")
    if info["sno"]!=sno:
        raise ValueError("wrong animation ID")
    return bytes(data)


def make_set(tags,sno=SET):
    data=bytearray(HEADER+0x1e0)
    struct.pack_into("<II",data,0,0xDEADBEEF,27)
    struct.pack_into("<I",data,HEADER,sno)
    struct.pack_into("<i",data,HEADER+0xc,-1)
    payload=struct.pack("<I",len(tags))+b"".join(struct.pack("<IIi",2,tag,clip) for tag,clip in sorted(tags.items()))
    descriptor(data,HEADER+0x10,payload)
    return bytes(data)


class Rig:
    def __init__(self, doc, project=WARDEN):
        self.project=project
        self.doc=doc
        joints=doc["joints"]
        self.names=[j["name"] for j in joints]
        self.hashes=[bone_hash(n) for n in self.names]
        self.index={name:i for i,name in enumerate(self.names)}
        if not 1<=len(joints)<=34 or len(set(self.hashes))!=len(joints):
            raise ValueError("unsupported rig size or duplicate joint")
        self.parent=[self.index[j["parent"]] if j["parent"] else -1 for j in joints]
        if self.parent.count(-1)!=1 or any(p>=i for i,p in enumerate(self.parent)):
            raise ValueError("rig needs one root and parents before children")
        self.rel=[transform(j["rest"]) for j in joints]
        self.model=[]
        for local,p in zip(self.rel,self.parent):
            self.model.append(compose(self.model[p] if p>=0 else IDENTITY,local))
        self.inv=list(map(inverse,self.model))

    def install(self, data, vertices, meta_end):
        b=HEADER
        bones,size=ani.block(data,b+0x18,0x228)
        if size<len(self.names)*256 or bones+size>meta_end:
            raise ValueError("not enough contiguous space for the authored bones")
        # The template's hardpoint block is reused for the new hardpoints.
        spots,room=struct.unpack_from("<II",data,b+0xbc)
        if room<len(HARDPOINTS)*HARDPOINT_SIZE or b+spots+room>meta_end:
            raise ValueError("the template has no room for the hardpoints")
        # Do not reference donor bone indices in optional Structure features.
        # Keep the ordinary geometry, global bounds and material descriptors.
        for start,end in ((0x10,0x14),(0x28,0x60),(0xa0,0x128),(0x140,0x168)):
            data[b+start:b+end]=bytes(end-start)
        data[bones:bones+size]=bytes(size)
        struct.pack_into("<III",data,b+0x14,len(self.names),bones-b,256*len(self.names))
        points=defaultdict(list)
        for xyz,_,_,weights in vertices:
            for i,w in weights:
                _,v,_=compose(self.inv[i],((0,0,0,1),xyz,1))
                points[i].append(v)
        for i,(h,parent,rest,model,inv) in enumerate(zip(self.hashes,self.parent,self.rel,self.model,self.inv)):
            at=bones+i*256
            struct.pack_into("<IIi",data,at,h,0,parent)
            v=points[i] or [(0,0,0)]
            low,high=zip(*[(min(r),max(r)) for r in zip(*v)])
            center=[(a+c)/2 for a,c in zip(low,high)]
            half=[max(.01,(c-a)/2) for a,c in zip(low,high)]
            struct.pack_into("<10f",data,at+0xc,*center,*half,*center,math.hypot(*half))
            for o,(q,t,s) in zip((0x34,0x54,0x74,0x94,0xb4),(model,inv,rest,model,inv)):
                struct.pack_into("<8f",data,at+o,*q,*t,s)
            struct.pack_into("<i",data,at+0xf8,-1)
        xyz=[v[0] for v in vertices] or [(0,0,0)]
        low,high=zip(*[(min(r),max(r)) for r in zip(*xyz)])
        table=hardpoints(low,high)
        data[b+spots:b+spots+room]=table+bytes(room-len(table))
        struct.pack_into("<iII",data,b+0xb8,len(HARDPOINTS),spots,len(table))

    def bind_actor(self, actor):
        out=bytearray(actor)
        struct.pack_into("<i",out,HEADER+0x68,self.project.base+5)
        return bytes(out)

    def assets(self):
        # Idle and neutral-standing tags on Skeleton A's existing AnimTree.
        # The stand-in combat test may resolve the slam through the attack tag;
        # that alone does not author hit logic.
        base=self.project.base
        aset=make_set({69632:base+3,69968:base+3,69776:base+4},base+5)
        assert actor_clips.animset(aset,base+5)[0]==-1
        return {"AnimSet":[(base+5,"ans",aset)], "Anim":[
            (base+3,"ani",native_clip(base+3,self.doc["idle"],self.hashes,True,base+1)),
            (base+4,"ani",native_clip(base+4,self.doc["slam"],self.hashes,False,base+1))]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("blender","pack","cpk","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--validate-only",action="store_true")
    a=p.parse_args()
    spec=a.blender/"project.json"
    project=ActorProject(**json.loads(spec.read_text())) if spec.exists() else WARDEN
    atlas=a.blender/"atlas.rgba"
    texture=None
    if atlas.is_file():
        raw=atlas.read_bytes()
        texture=(math.isqrt(len(raw)//4),raw)
    rows=build(json.loads((a.blender/"mesh.json").read_text()),a.pack,a.cpk,a.out,
          Rig(json.loads((a.blender/"rig.json").read_text()),project),
          texture=texture,validate_only=a.validate_only)
    for row in rows:
        print(*row)


if __name__=="__main__":
    main()
