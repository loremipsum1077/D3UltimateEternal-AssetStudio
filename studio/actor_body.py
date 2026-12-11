"""Write an authored skinned mesh and atlas on the body template (Skeleton A's storage layout).

The template supplies only the packed-geometry and material layout; every vertex, bone and
pixel is the author's. Used by the Monster wizard (wizard/monster.py) and by the Bell
Warden sample (`python3 actor_body.py --mesh ... --pack ... --cpk ... --out ...`).
"""
import argparse
import json
import math
from pathlib import Path
import struct
import sys
import shutil

from actor_clips import CPK, read_toc
import animation as ani
from export_glb import appearance
from materials import array
from actor_project import WARDEN
from textures import level, png, read_local

HEADER = 16
ACTOR, APP, TEX = 910307, 910308, 910309
TEMPLATE_ACTOR, TEMPLATE_APP, TEMPLATE_TEX = 5393, 15379, 48550


def append_section(out, payload):
    out.extend(bytes(-len(out) % 16))
    offset = len(out)-HEADER
    out.extend(payload)
    return offset, len(payload)


def require(data, sno, version=None):
    # The PS4 pack's Appearance files are version 305, the Switch's 306, with one layout.
    versions = {305, 306} if version == 305 else {version}
    if (ani.uint(data,0) != 0xDEADBEEF or ani.uint(data,HEADER) != sno
            or (version is not None and ani.uint(data,4) not in versions)):
        raise ValueError("unexpected donor id or version")


def weight_bytes(pairs, lookup):
    if not 1 <= len(pairs) <= 3 or len({i for i, _ in pairs}) != len(pairs):
        raise ValueError("expected one to three distinct influences")
    if not all(i in lookup and math.isfinite(w) and w > 0 for i,w in pairs):
        raise ValueError("unknown joint or invalid weight")
    pairs=sorted(pairs,key=lambda pair:(-pair[1],pair[0]))
    total=sum(w for _,w in pairs)
    vals=[255*w/total for _,w in pairs]
    quant=[int(w) for w in vals]
    for i in sorted(range(len(vals)),key=lambda k:vals[k]-quant[k],reverse=True)[:255-sum(quant)]:
        quant[i]+=1
    p=[lookup[j] for j,_ in pairs]
    return tuple(p+[0]*(4-len(p))),tuple(quant+[0]*(4-len(quant)))


def pack_geometry(doc, expected):
    rows=doc["vertices"]
    if doc["bones"] != expected or not 3 <= len(rows) <= 65535:
        raise ValueError("wrong rig or unsupported vertex count")
    palette=sorted({i for _,_,_,pairs in rows for i,_ in pairs})
    if len(palette)>64 or any(not isinstance(i,int) or not 0<=i<len(expected) for i in palette):
        raise ValueError("unsupported skin palette")
    lookup={idx:p for p,idx in enumerate(palette)}
    if any(not all(map(math.isfinite,xyz)) or len(xyz)!=3 for xyz,*_ in rows):
        raise ValueError("invalid vertex")
    lo,hi = zip(*[(min(v),max(v)) for v in zip(*(p for p,*_ in rows))])
    center = tuple((a+b)/2 for a,b in zip(lo,hi))
    half = tuple((b-a)/2 for a,b in zip(lo,hi))
    step = tuple(max(1/65536,v/32760) for v in half)
    packed = bytearray()
    for p,n,uv,w in rows:
        if len(n)!=3 or len(uv)!=2 or not all(math.isfinite(x) and 0<=x<=1 for x in uv):
            raise ValueError("invalid normal or atlas coordinate")
        ln=math.hypot(*n)
        if not math.isfinite(ln) or ln<1e-6:
            raise ValueError("invalid normal")
        xyz = [round((a-b)/c) for a,b,c in zip(p,center,step)]
        normal=[min(255,max(0,round((x/ln+1)*127.5))) for x in n]
        uv0=[round((x+64)*512) for x in uv]
        uv1=[round((x+4)*8192) for x in uv]
        joints,weights=weight_bytes(w,lookup)
        packed.extend(struct.pack("<3hH12B4H8B",*xyz,0,*normal,255,
                                  *([255]*4),*([0]*4),*uv0,*uv1,*joints,*weights))
    tris=doc["triangles"]
    if not tris or any(len(t)!=3 or len(set(t))!=3 or any(
            not isinstance(i,int) or not 0<=i<len(rows) for i in t) for t in tris):
        raise ValueError("invalid triangle list")
    indices=b"".join(struct.pack("<3H",*tri) for tri in tris)
    return palette, center, half, step, packed, indices


def make_appearance(donor, doc, rig=None, project=WARDEN):
    require(donor,TEMPLATE_APP,305)
    hashes,_,_,_,_=appearance(donor,2)
    names = [f"Bone_{h:08x}" for h in hashes] if rig is None else rig.names
    palette, center, half, step, vertices, indices=pack_geometry(doc,names)
    out=bytearray(donor)
    struct.pack_into("<I",out,HEADER,project.base+1)
    at,count=ani.block(out,HEADER+0x64,0x228)
    if count!=3*0xf0 or ani.uint(out,HEADER+0x78)!=0:
        raise ValueError("unexpected Skeleton A geometry")
    sub=bytearray(out[at+0x1e0:at+0x2d0])
    material_hash=ani.uint(sub,0x64)
    if material_hash != 0x2e165aea:
        raise ValueError("unexpected default body material")
    for p in range(at,at+count,0xf0):
        s, sz=ani.block(out,p+0xb8,0x228)
        for entry in range(s,s+sz,0x68):
            for desc in (0x28,0x40):
                x, n=ani.block(out,entry+desc,0x228)
                out[x:x+n]=bytes(n)
    # No old geometry gets referenced by the new asset. The rig, collision
    # and material definitions are retained from the local donor template.
    sub[0xb8:0xd8]=bytes(32)
    struct.pack_into("<6f",sub,0x6c,*center,*half)
    struct.pack_into("<6f",sub,0xd8,*center,*step)
    # GroupDefinition only deserializes metadata before the first deferred
    # vertex/index stream. Reuse the first metadata slots; append only GPU
    # buffers, which AppearanceGroupDef reads separately by descriptor.
    meta_end=HEADER+ani.uint(out,HEADER+0x210)
    first_skin, skin_size=ani.block(out,at+0xb8,0x228)
    first_palette, palette_size=ani.block(out,first_skin+4,0x228)
    if (skin_size!=0x68 or len(palette)*4>palette_size
            or max(at+count,first_skin+skin_size,first_palette+palette_size)>meta_end):
        raise ValueError("donor has insufficient contiguous mesh metadata space")
    skin=bytearray(0x68)
    pack=struct.pack("<"+"I"*len(palette),*palette)
    out[first_palette:first_palette+palette_size]=pack+bytes(palette_size-len(pack))
    struct.pack_into("<I2I",skin,0,len(palette),first_palette-HEADER,len(pack))
    struct.pack_into("<I",skin,0x18,len(vertices)//36)
    struct.pack_into("<2I",skin,0x28,*append_section(out,vertices))
    struct.pack_into("<I",skin,0x30,len(indices)//2)
    struct.pack_into("<2I",skin,0x40,*append_section(out,indices))
    out[first_skin:first_skin+skin_size]=skin
    struct.pack_into("<2I",sub,0xb8,first_skin-HEADER,skin_size)
    out[at:at+count]=sub+bytes(count-len(sub))
    struct.pack_into("<3I",out,HEADER+0x60,1,at-HEADER,len(sub))
    struct.pack_into("<4f",out,HEADER+0x90,*center,math.hypot(*half))
    struct.pack_into("<6f",out,HEADER+0x128,*center,*half)
    entry,= (p for p in array(out, HEADER+0x170,0x18) if ani.uint(out,p)==material_hash)
    for look in array(out,entry+8,0xf8):
        struct.pack_into("<I",out,look,ani.uint(out,look)|1)
        entries=array(out,look+0x18+0x4c,0x20)
        first=next(p for p in entries if ani.uint(out,p)==1)
        struct.pack_into("<i",out,first+0x18,project.base+2)
    if rig is not None:
        rig.install(out, doc["vertices"], meta_end)
    return bytes(out)


def rgba_atlas(size):
    # An authored copper/iron/textile swatch sheet, with hand-set palette and
    # bounded variation inside each repeatable tile. No game pixels are reused.
    colors=((135,85,37),(205,153,65),(43,107,88),(49,57,65),
            (109,32,45),(78,218,159),(153,119,62),(95,52,26))
    result=bytearray()
    for y in range(size):
        for x in range(size):
            i=x*4//size+4*(y*2//size)
            xx=(x*4/size)%1; yy=(y*2/size)%1
            grain=math.sin(39*xx+31*yy)*math.sin(27*yy-21*xx)
            edge=math.exp(-25*min(xx,yy,1-xx,1-yy))
            m=(.92+.17*grain+.12*edge+.08*math.sin(6*xx+5*yy))
            if i==0:
                m*=.84+.21*math.cos(15*xx+math.sin(11*yy))
            if i==4:
                m*=.87+.14*math.sin(48*xx)**2
            result.extend((*[max(0,min(255,round(k*m))) for k in colors[i]],255))
    return bytes(result)


def make_texture(donor,size=128,*,project=WARDEN,rgba=None):
    require(donor,TEMPLATE_TEX,66)
    # Use the existing PS4 pack writer for the already-supported GPU layout.
    import recomp_tools
    recomp_tools.use("ps4")
    from ps4pack import package
    off,_=ani.block(donor,HEADER+0x30)
    out=bytearray(donor[:off])
    if rgba is None:
        rgba=rgba_atlas(size)
    if size not in (32,64,128,256,512) or len(rgba)!=size*size*4:
        raise ValueError("Atlas must be a square RGBA image (32–512px, power of two)")
    levels=[rgba]
    width=size
    while width>1:
        half=width//2
        v=levels[-1]
        levels.append(bytes(sum(v[4*((2*y+dy)*width+2*x+dx)+c] for dx,dy in
                  ((0,0),(1,0),(0,1),(1,1)))//4 for y in range(half) for x in range(half) for c in range(4)))
        width=half
    gpu=package(0,size,size,levels)
    struct.pack_into("<I",out,HEADER,project.base+2)
    struct.pack_into("<8I",out,HEADER+0x10,0,size,size,1,1,0,0,len(levels)-1)
    struct.pack_into("<2I",out,HEADER+0x30,off-HEADER,len(gpu))
    packed=bytes(out)+gpu
    if level(packed,project.base+2)!=(0,size,size,rgba):
        raise ValueError("authored texture does not decode back to the source")
    return packed,png(size,size,rgba)


def make_actor(data,project=WARDEN):
    require(data,TEMPLATE_ACTOR)
    if ani.uint(data,HEADER+0x14)!=TEMPLATE_APP:
        raise ValueError("reference actor does not use reference rig")
    result=bytearray(data)
    struct.pack_into("<I",result,HEADER,project.base)
    struct.pack_into("<I",result,HEADER+0x14,project.base+1)
    return bytes(result)


def build(mesh,pack,cpk,out,rig=None,*,texture=None,validate_only=False):
    project=rig.project if rig else WARDEN
    entries=project.entries if rig else project.entries[:3]
    ids={(group,sno) for group,sno,_ in entries}
    names={name.lower() for _,_,name in entries}
    def member(archive,name):
        candidates=[i for i,n in enumerate(archive.names) if n.lower()==name.lower()]
        if len(candidates)!=1:
            raise ValueError(f"missing or ambiguous archive member {name!r}")
        return archive.get(candidates[0])
    archive=CPK(cpk)
    try:
        toc=read_toc(member(archive,"CoreTOC.dat"))
        if any((g,i) in ids or n.lower() in names for g,i,n in toc):
            raise ValueError("ID/name collides with base TOC")
        actor=make_actor(member(archive,"Actor\\Skeleton_A.acr"),project)
    finally:
        archive.f.close()
    stock_index=(pack/"index.txt").read_text()
    for line in stock_index.splitlines():
        p=line.split(None,2)
        if len(p)==3 and not line.startswith("#") and ((int(p[0]),int(p[1])) in ids or p[2].lower() in names):
            raise ValueError("ID/name collides with the loose pack")
    if rig is not None:
        actor=rig.bind_actor(actor)
    app=make_appearance(read_local(pack/"Appearance"/f"{TEMPLATE_APP}.app"),mesh,rig,project)
    size,rgba=texture if texture is not None else (128,None)
    tex,atlas=make_texture(read_local(pack/"Textures"/f"{TEMPLATE_TEX}.tex"),size,project=project,rgba=rgba)
    expected=len(mesh["triangles"])
    *_,primitives=appearance(app,0)
    if sum(len(m[3])//3 for m in primitives)!=expected:
        raise ValueError("native Appearance re-read is missing triangles")
    wanted={"Actor":(project.base,"acr",actor),"Appearance":(project.base+1,"app",app),
            "Textures":(project.base+2,"tex",tex)}
    wanted={folder:[value] for folder,value in wanted.items()}
    if rig is not None:
        wanted.update(rig.assets())
    for folder,assets in wanted.items():
        for sno,ext,_ in assets:
            candidate=pack/folder/f"{sno}.{ext}"
            if candidate.exists() or candidate.is_symlink():
                raise ValueError(f"Asset ID collides with a physical file: {candidate.name}")
    if validate_only:
        return entries
    out.mkdir()
    try:
        # Link individual members only in groups receiving additions; other
        # groups can share an unchanged directory. Never write through a link.
        for src in pack.iterdir():
            if src.name in ("index.txt","data.d3pack","asset_studio_encounter.txt"):
                continue
            dst=out/src.name
            if src.name in wanted:
                dst.mkdir()
                for asset in src.iterdir():
                    (dst/asset.name).symlink_to(asset.resolve())
            else:
                dst.symlink_to(src.resolve())
        if (pack/"data.d3pack").is_file():
            (out/"data.d3pack").symlink_to((pack/"data.d3pack").resolve())
        for folder,assets in wanted.items():
            dst=out/folder
            dst.mkdir(exist_ok=True)
            for sno,ext,data in assets:
                with (dst/f"{sno}.{ext}").open("xb") as stream:
                    stream.write(data)
        with (out/"index.txt").open("x") as dst:
            dst.write(stock_index.rstrip()+"\n")
            for group,sno,name in entries:
                dst.write(f"{group} {sno} {name}\n")
        (out/(project.name+" Atlas.png")).write_bytes(atlas)
        if rig:
            (out/"asset_studio_encounter.txt").write_text(project.encounter(),encoding="ascii")
    except (OSError, ValueError):
        # Only remove the directory that this call just created. shutil's
        # directory walk does not follow the links to the donor pack.
        shutil.rmtree(out)
        raise
    return entries


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("mesh","pack","cpk","out"):
        p.add_argument("--"+name,type=Path,required=True)
    args=p.parse_args()
    build(json.loads(args.mesh.read_text()),args.pack,args.cpk,args.out)


if __name__=="__main__":
    main()
