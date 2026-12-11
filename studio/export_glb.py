#!/usr/bin/env python3
"""Export a PS4-data 2.7.7 packed skinned subobject and one native clip to GLB.

Use the desktop packer's converted Appearance (.app, PS4 tag 305) and a native
PS4 animation (.ani, tag 130). Optionally embed the selected look's diffuse map.
"""
import argparse
import bisect
import json
import math
from pathlib import Path
import struct

import animation as ani
from materials import gltf_materials


def unpack(data, pos, fmt, end=None):
    fmt = "<" + fmt
    return struct.unpack_from(fmt, data, ani.checked_range(
        data, pos, struct.calcsize(fmt), end))


def unit(q):
    length = math.hypot(*q)
    if not math.isfinite(length) or length < 1e-8:
        raise ValueError("invalid quaternion")
    return tuple(v / length for v in q)


def qmul(a, b):
    x, y, z, w = a
    j, k, l, m = b
    return (w*j + x*m + y*l - z*k, w*k + y*m + z*j - x*l,
            w*l + z*m + x*k - y*j, w*m - x*j - y*k - z*l)


def rotate(q, v):
    return qmul(qmul(q, (*v, 0)), (-q[0], -q[1], -q[2], q[3]))[:3]


def compose(a, b):
    q, t, s = a
    rq, rt, rs = b
    return (unit(qmul(q, rq)),
            tuple(x + y for x, y in zip(t, rotate(q, tuple(v*s for v in rt)))),
            s * rs)


def matrix(prs):
    q, t, s = prs
    # GLB stores columns, not rows.
    columns = [(*rotate(q, tuple(s if i == j else 0 for i in range(3))), 0)
               for j in range(3)]
    return (*columns[0], *columns[1], *columns[2], *t, 1)


def prs(data, at):
    x, y, z, w, a, b, c, s = unpack(data, at, "8f")
    if not all(map(math.isfinite, (a, b, c, s))) or s <= 0:
        raise ValueError("invalid bind transform")
    return unit((x, y, z, w)), (a, b, c), s


def exact(data, descriptor, count, stride, floor):
    start, size = ani.block(data, descriptor, floor)
    if count < 1 or size != count * stride:
        raise ValueError(f"unexpected array size at {descriptor - ani.HEADER:#x}")
    return start


def uv(data, at, domain):
    u, v = unpack(data, at, "2H")
    scale = (2 * domain) / 65536
    return u * scale - domain, v * scale - domain


def appearance(data, subobject):
    b = ani.HEADER
    # 305: a PS4 Appearance in the Switch layout (ps4pack --models); 306: the Switch's own.
    if len(data) > ani.MAX_ASSET or unpack(data, 0, "I")[0] != 0xDEADBEEF or \
            unpack(data, 4, "I")[0] not in (305, 306):
        raise ValueError("expected an Appearance in the Switch layout (version 305 or 306)")
    nb = ani.uint(data, b + 0x14)
    bones = exact(data, b + 0x18, nb, 0x100, 0x228)
    hashes, parents, binds, inverses = [], [], [], []
    for i in range(nb):
        p = bones + i * 0x100
        h, parent = unpack(data, p, "I4xi")
        if not -1 <= parent < i:
            raise ValueError("expected parent before child")
        hashes.append(h)
        parents.append(parent)
        binds.append(prs(data, p + 0x94))
        inverses.append(prs(data, p + 0xb4))
    if len(set(hashes)) != nb or nb > 65535:
        raise ValueError("duplicate or too many joints")
    count = ani.uint(data, b + 0x60)
    if not 0 <= subobject < count:
        raise ValueError("subobject outside high-detail geometry set")
    p = exact(data, b + 0x64, count, 0xf0, 0x228) + subobject * 0xf0
    flags = ani.uint(data, p)
    if flags & ((1 << 15) | (1 << 16)) != ((1 << 15) | (1 << 16)):
        raise ValueError("only packed skinned geometry is supported")
    start, size = ani.block(data, p + 0xb8, 0x228)
    if not size or size % 0x68:
        raise ValueError("unexpected skin-segment table")
    offset = unpack(data, p + 0xd8, "3f")
    step = unpack(data, p + 0xe4, "3f")
    primitives = []
    for sk in range(start, start + size, 0x68):
        count = ani.uint(data, sk)
        pal = unpack(data, exact(data, sk + 4, count, 4, 0x228), str(count) + "I")
        if any(j >= nb for j in pal):
            raise ValueError("joint palette points outside the rig")
        nv, ni = ani.uint(data, sk + 0x18), ani.uint(data, sk + 0x30)
        vertices = exact(data, sk + 0x28, nv, 36, 0x228)
        indices = unpack(data, exact(data, sk + 0x40, ni, 2, 0x228), str(ni) + "H")
        if ni % 3 or max(indices) >= nv:
            raise ValueError("expected local triangle-list indices")
        xyz, joints, weights, normals, uv0, uv1 = [], [], [], [], [], []
        for v in range(vertices, vertices + nv*36, 36):
            pos = tuple(x * y + z for x, y, z in zip(unpack(data, v, "3h"), step, offset))
            j = unpack(data, v + 28, "4B")
            w = unpack(data, v + 32, "4B")
            if not all(map(math.isfinite, pos)) or sum(w) != 255 or w[3] or any(
                    k >= len(pal) for k, value in zip(j, w) if value):
                raise ValueError("invalid position or skin weights")
            # D3 stores biased unsigned normals, with a spare fourth byte.
            n = tuple(c/127.5-1 for c in unpack(data, v+8, "3B"))
            length = math.hypot(*n)
            normals.append(tuple(c/length for c in n))
            uv0.append(uv(data, v+0x14, 64))
            uv1.append(uv(data, v+0x18, 4))
            xyz.append(pos)
            joints.append(tuple(pal[k] if value else 0 for k, value in zip(j, w)))
            weights.append(w)
        primitives.append((xyz, joints, weights, indices, normals, uv0, uv1))
    local = [bind if p < 0 else compose(inverses[p], bind)
             for p, bind in zip(parents, binds)]
    return hashes, parents, local, inverses, primitives


def curve(data, desc, frames, floor, rotation):
    start, size = ani.key_block(data, desc, floor)
    if not size:
        return [0], [(0, 0, 0, 1) if rotation else (1, 1, 1)]
    limit = start + size
    width = 1 if frames < 256 else 2 if frames < 65536 else 4
    code = {1: "B", 2: "H", 4: "I"}[width]
    count = unpack(data, start, code, limit)[0]
    scalar = 2 if rotation else unpack(data, start + width, "B", limit)[0]
    if not 1 <= count <= frames or scalar not in (1, 2, 4):
        raise ValueError("unsupported rotation/scale curve")
    t = start + (width if rotation else ani.align(width + 1, width))
    keys = unpack(data, t, f"{count}{code}", limit)
    if keys[-1] >= frames or any(a >= b for a, b in zip(keys, keys[1:])):
        raise ValueError("invalid curve key times")
    value = start + ani.align(t - start + width*count, scalar)
    if rotation:
        return keys, [unit(unpack(data, value+8*i, "4h", limit)) for i in range(count)]
    raw = unpack(data, value, str(count) + {1: "B", 2: "H", 4: "f"}[scalar], limit)
    scales = [v / {1: 127, 2: 32767, 4: 1}[scalar] for v in raw]
    if not all(math.isfinite(v) and v > 0 for v in scales):
        raise ValueError("invalid animated scale")
    return keys, [(v,)*3 for v in scales]


def sample(keys, values, frame, rotation=False):
    if len(keys) == 1:
        return values[0]
    hi = max(1, min(bisect.bisect_right(keys, frame), len(keys)-1))
    lo = hi - 1
    t = (frame-keys[lo]) / (keys[hi]-keys[lo])
    mixed = tuple((1-t)*a + t*b for a, b in zip(values[lo], values[hi]))
    return unit(mixed) if rotation else mixed


class Glb:
    def __init__(self):
        self.blob = bytearray()
        self.doc = {"asset": {"version": "2.0", "generator": "D3 Asset Studio"},
                    "bufferViews": [], "accessors": []}

    def binary_view(self, data):
        self.blob.extend(bytes(-len(self.blob) % 4))
        offset = len(self.blob)
        self.blob.extend(data)
        views = self.doc["bufferViews"]
        views.append(dict(buffer=0, byteOffset=offset, byteLength=len(data)))
        return len(views)-1

    def accessor(self, rows, fmt, component, kind, *, target=None, bounds=False,
                 normalized=False):
        self.blob.extend(bytes(-len(self.blob) % 4))
        offset = len(self.blob)
        pack = struct.Struct("<" + fmt).pack
        for row in rows:
            self.blob.extend(pack(*row))
        views = self.doc["bufferViews"]
        accessors = self.doc["accessors"]
        view = dict(buffer=0, byteOffset=offset, byteLength=len(self.blob)-offset)
        if target:
            view["target"] = target
        views.append(view)
        acc = dict(bufferView=len(views)-1, componentType=component, count=len(rows), type=kind)
        if bounds:
            axis = list(zip(*rows))
            acc.update(min=list(map(min, axis)), max=list(map(max, axis)))
        if normalized:
            acc["normalized"] = True
        accessors.append(acc)
        return len(accessors)-1

    def finish(self):
        self.blob.extend(bytes(-len(self.blob) % 4))
        self.doc["buffers"] = [{"byteLength": len(self.blob)}]
        data = json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode()
        data += b" " * (-len(data) % 4)
        return (struct.pack("<4sII", b"glTF", 2, 28+len(data)+len(self.blob))
                + struct.pack("<I4s", len(data), b"JSON") + data
                + struct.pack("<I4s", len(self.blob), b"BIN\0") + self.blob)


def append_clip(g, clip, index, hashes, local, name=None):
    info, _, _ = ani.describe(clip, index)
    count = info["frame_count"]
    if count > 4096 or len(hashes)*count > 250000:
        raise ValueError("clip exceeds sampled animation size limit")
    p, floor = ani.permutation(clip, index)
    order = {int(b["hash"], 16): b["index"] for b in info["bones"]}
    if len(order) != len(info["bones"]) or not set(hashes).intersection(order):
        raise ValueError("clip and appearance have different bone sets")
    rt = exact(clip, p+0xc0, len(order), 16, floor)
    st = exact(clip, p+0xd0, len(order), 16, floor)
    time = g.accessor([(i/info["frames_per_second"],) for i in range(count)],
                      "f", 5126, "SCALAR", bounds=True)
    channels, samplers = [], []
    for joint, h in enumerate(hashes):
        j = order.get(h)
        if j is None:
            # The native cache starts at the parent-relative bind pose and
            # tracks map by hash. Reset unkeyed joints when switching actions.
            q, t, scale = local[joint]
            ti, tv = [0], [t]
            ri, rv = [0], [q]
            si, sv = [0], [(scale,)*3]
        else:
            if info["bones"][j]["translation_bytes"]:
                _, _, ti, tv = ani.read_track(clip, index, j)
            else:
                ti, tv = [0], [local[joint][1]]
            ri, rv = curve(clip, rt+j*16, count, floor, True)
            si, sv = curve(clip, st+j*16, count, floor, False)
        for kind, keys, vals in (("translation", ti, tv), ("rotation", ri, rv),
                                 ("scale", si, sv)):
            rotation = kind == "rotation"
            rows = [sample(keys, vals, f, rotation) for f in range(count)]
            if rotation:
                for i in range(1, len(rows)):
                    if sum(a*b for a,b in zip(rows[i-1], rows[i])) < 0:
                        rows[i] = tuple(-v for v in rows[i])
            dst = g.accessor(rows, "4f" if rotation else "3f", 5126,
                             "VEC4" if rotation else "VEC3")
            channels.append(dict(sampler=len(samplers), target=dict(node=joint, path=kind)))
            samplers.append(dict(input=time, output=dst, interpolation="LINEAR"))
    g.doc.setdefault("animations", []).append(
        dict(name=name or f"Anim_{info['sno']}_{index}", channels=channels, samplers=samplers,
             extras={"diabloSno": info["sno"], "permutation": index,
                     "sourceFPS": info["frames_per_second"]}))


def export(app, clip, index, subobject, *, pack=None, look=0, ffmpeg="ffmpeg",
           extra_clips=(), clip_name=None, all_looks=False):
    hashes, parents, local, inverses, meshes = appearance(app, subobject)
    g = Glb()
    nodes = [dict(name=f"Bone_{h:08x}", translation=t, rotation=q, scale=[s]*3)
             for h, (q, t, s) in zip(hashes, local)]
    roots = []
    for i, parent in enumerate(parents):
        if parent < 0:
            roots.append(i)
        else:
            nodes[parent].setdefault("children", []).append(i)
    primitives = []
    if pack is not None:
        sub = ani.HEADER + ani.uint(app, ani.HEADER+0x64) + 0xf0*subobject
        looks = gltf_materials(g, pack, app, ani.uint(app, sub+0x64), look, ffmpeg, all_looks)
        if all_looks:
            key = "KHR_materials_variants"
            g.doc["extensionsUsed"] = [key]
            g.doc["extensions"] = {key: {"variants": [
                {"name": f"Diablo look {variant:02d}"} for variant in looks]}}
            variants = [{"material": m, "variants": [k for k,v in looks.items() if v==m]}
                        for m in sorted(set(looks.values()))]
    for xyz, joints, weights, indices, normals, uv0, uv1 in meshes:
        attrs = {
            "POSITION": g.accessor(xyz, "3f", 5126, "VEC3", target=34962, bounds=True),
            "NORMAL": g.accessor(normals, "3f", 5126, "VEC3", target=34962),
            "TEXCOORD_0": g.accessor(uv0, "2f", 5126, "VEC2", target=34962),
            "TEXCOORD_1": g.accessor(uv1, "2f", 5126, "VEC2", target=34962),
            "JOINTS_0": g.accessor(joints, "4H", 5123, "VEC4", target=34962),
            "WEIGHTS_0": g.accessor(weights, "4B", 5121, "VEC4", target=34962, normalized=True),
        }
        ids = g.accessor([(i,) for i in indices], "H", 5123, "SCALAR", target=34963)
        primitive = dict(attributes=attrs, indices=ids)
        if pack is not None:
            primitive["material"] = looks[look]
            if all_looks:
                primitive["extensions"] = {key: {"mappings": variants}}
        primitives.append(primitive)
    mesh = len(nodes)
    nodes.append(dict(name=f"Appearance_{ani.uint(app, 16)}_{subobject}", mesh=0, skin=0))
    root = len(nodes)
    nodes.append(dict(name="Diablo III (Z-up)", children=[*roots, mesh],
                      rotation=[-math.sqrt(0.5), 0, 0, math.sqrt(0.5)]))
    ibm = g.accessor(list(map(matrix, inverses)), "16f", 5126, "MAT4")
    g.doc.update(nodes=nodes, scenes=[{"nodes": [root]}], scene=0,
                 meshes=[{"primitives": primitives}],
                 skins=[dict(joints=list(range(mesh)), inverseBindMatrices=ibm, skeleton=root)])
    append_clip(g, clip, index, hashes, local, clip_name)
    for name, data, perm in extra_clips:
        append_clip(g, data, perm, hashes, local, name)
        if len(g.blob) > ani.MAX_ASSET:
            raise ValueError("multi-clip export exceeds size limit")
    return g.finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("appearance", type=Path)
    parser.add_argument("animation", type=Path)
    parser.add_argument("--permutation", default=0, type=int)
    parser.add_argument("--subobject", default=0, type=int)
    parser.add_argument("--pack", type=Path, help="local Material/ and Textures/ pack for embedded diffuse")
    parser.add_argument("--look", default=0, type=int)
    parser.add_argument("--all-looks", action="store_true")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--add-clip", action="append", type=Path, default=[],
                        help="another matching native clip, permutation zero (repeatable)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if len(args.add_clip) > 127 or any(f.stat().st_size > ani.MAX_ASSET
                for f in (args.appearance, args.animation, *args.add_clip)):
            raise ValueError("input exceeds asset size limit")
        data = export(args.appearance.read_bytes(), args.animation.read_bytes(),
                      args.permutation, args.subobject, pack=args.pack, look=args.look,
                      ffmpeg=args.ffmpeg, all_looks=args.all_looks,
                      extra_clips=((p.stem, p.read_bytes(), 0) for p in args.add_clip))
        with args.out.open("xb") as file:
            file.write(data)
    except (ValueError, OSError, struct.error, OverflowError) as err:
        parser.exit(1, f"GLB export: {err}\n")


if __name__ == "__main__":
    main()
