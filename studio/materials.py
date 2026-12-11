"""Resolve base and master material slots from a PS4-data desktop pack or a library.

root is a pack folder (Material/<sno>.mat, Textures/<sno>.tex) or an object with
material(sno) -> bytes and texture_png(sno, ffmpeg) -> PNG bytes."""
import struct

import animation as ani
from textures import read_local, to_png

# MaterialTextureEntry and SubObjectAppearance in the decomp. The selected
# slots retain their subobject assignment when a master material is present.
MASTER_LOCAL_SLOTS = {2, 18, 19, 55, 58}


def array(data, position, stride):
    start, size = ani.block(data, position)
    if size % stride:
        raise ValueError("bad material array stride")
    return range(start, start + size, stride)


def bindings(data, uber):
    out, seen = {}, set()
    for p in array(data, uber + 0x4C, 0x20):
        slot, sno = ani.uint(data,p), struct.unpack_from("<i", data, p+0x18)[0]
        if slot in seen:
            raise ValueError("duplicate material texture slot")
        seen.add(slot)
        if sno >= 0:
            out[slot] = sno
    return out


def material(data, subobject_hash, look, root):
    look_count, count = struct.unpack_from("<2I", data, 16+0x168)
    if not 0 <= look < look_count:
        raise ValueError("appearance look is out of range")
    entries = array(data, 16+0x170, 0x18)
    if len(entries) != count:
        raise ValueError("appearance material count mismatch")
    matches = [p for p in entries if ani.uint(data,p) == subobject_hash]
    if len(matches) != 1:
        raise ValueError("no unique material for subobject hash")
    looks = array(data, matches[0]+8, 0xF8)
    if len(looks) != look_count:
        raise ValueError("subobject look count mismatch")
    p = looks[look]
    local = bindings(data, p+0x18)
    master = struct.unpack_from("<i", data, p+0x80)[0]
    if master >= 0:
        external = (root.material(master) if hasattr(root, "material")
                    else read_local(root/"Material"/f"{master}.mat"))
        if len(external) < 16+0x88 or ani.uint(external, 0) != 0xDEADBEEF or ani.uint(external,16) != master:
            raise ValueError("wrong master material header or SNO")
        resolved = bindings(external, 16+0x20)
        resolved.update({slot:sno for slot,sno in local.items() if slot in MASTER_LOCAL_SLOTS})
    else:
        resolved = local
    return master, resolved


def gltf_materials(glb, root, app, material_hash, look, ffmpeg, all_looks=False):
    count = ani.uint(app, 16+0x168)
    if not 1 <= count <= 128 or not 0 <= look < count:
        raise ValueError("unsupported look count or index")
    images, textures, mats, decoded, signatures, mapping = [], [], [], {}, {}, {}
    for variant in (range(count) if all_looks else (look,)):
        master, slots = material(app, material_hash, variant, root)
        signature = master, tuple(sorted(slots.items()))
        if signature in signatures:
            mapping[variant] = signatures[signature]
            mats[mapping[variant]]["extras"]["diabloLooks"].append(variant)
            continue
        pbr = {"metallicFactor": 0., "roughnessFactor": 0.85}
        mat = {"name": f"Look {variant:02d} / {material_hash:08x}", "pbrMetallicRoughness": pbr,
               "extras": {"diabloMasterMaterial": master, "diabloTextureSlots": slots,
                          "diabloLooks": [variant]}}
        failed = {}
        for slot, sno in sorted(slots.items()):
            if sno not in decoded:
                try:
                    payload = (root.texture_png(sno, ffmpeg) if hasattr(root, "texture_png")
                               else to_png(read_local(root/"Textures"/f"{sno}.tex"), sno, ffmpeg))
                except (OSError, ValueError, KeyError):
                    failed[str(slot)] = "texture missing or unsupported"
                    continue
                view = glb.binary_view(payload)
                decoded[sno] = len(images)
                images.append({"bufferView": view, "mimeType": "image/png", "name": f"Texture {sno}"})
                textures.append({"source": decoded[sno], "sampler": 0})
            if slot == 1:
                pbr["baseColorTexture"] = {"index": decoded[sno]}
        if variant == look and "1" in failed:
            raise ValueError(f"selected look's diffuse texture {slots[1]} is missing or unsupported")
        mat["extras"]["diabloTextureImages"] = {slot: decoded[sno] for slot, sno in slots.items()
                                                 if sno in decoded}
        if failed:
            mat["extras"]["diabloUnconvertedTextures"] = failed
        mapping[variant] = signatures[signature] = len(mats)
        mats.append(mat)
    if images:
        glb.doc.update(images=images, textures=textures, samplers=[{"wrapS": 10497, "wrapT": 10497}])
    glb.doc["materials"] = mats
    return mapping
