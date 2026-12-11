"""Read preview bindings from local PS4-data assets; output goes to scratch."""
import argparse
import json
import math
from pathlib import Path
import struct

import animation as ani
from materials import bindings


def label_hash(label):
    result = 0
    for c in label.lower().encode("ascii"):
        result = (result * 33 + c) & 0xffffffff
    return result


def typed(data, sno, version=None):
    if (ani.uint(data, 0) != 0xDEADBEEF or ani.uint(data, 16) != sno
            or (version is not None and ani.uint(data, 4) != version)):
        raise ValueError("wrong asset header, version or SNO")


def hardpoint(data, sno, label):
    typed(data, sno, 305)
    start, size = ani.block(data, 16 + 0xbc, 0x228)
    if size != ani.uint(data, 16 + 0xb8) * 40:
        raise ValueError("unexpected hardpoint array size")
    want = label_hash(label)
    matches = [p for p in range(start, start+size, 40)
               if struct.unpack_from("<2I", data, p) == (want, 0)]
    if len(matches) != 1:
        raise ValueError("hardpoint missing or ambiguous")
    bone, *transform = struct.unpack_from("<i7f", data, matches[0]+8)
    count = ani.uint(data, 16 + 0x14)
    start, size = ani.block(data, 16 + 0x18, 0x228)
    if not 0 <= bone < count or size != count*0x100 or not all(map(math.isfinite, transform)):
        raise ValueError("invalid bound hardpoint")
    bone_hash = ani.uint(data, start+bone*0x100)
    model_inverse = struct.unpack_from("<8f", data, start+bone*0x100+0x54)
    return dict(label=label, hash=f"{want:08x}", bone=f"Bone_{bone_hash:08x}",
                bone_index=bone, rotation_xyzw=transform[:4], position=transform[4:],
                bone_model_inverse=model_inverse)


def particle(data, sno, representation):
    # Version 192 may appear on both bodies; the caller must declare provenance.
    typed(data, sno, 192)
    if representation not in ("archive", "staged"):
        raise ValueError("declare archive or staged particle provenance")
    staged = representation == "staged"
    body = 0x2c0 if staged else 0x2b0
    ani.checked_range(data, 16, body)
    if staged and any(data[16+0x290:16+0x2a0]):
        raise ValueError("expected an empty PS4 pack ParticleQuad field")
    spans = []
    # Console interpolation path arrays precede the inserted field.
    for pos in range(0x118, 0x289, 0x10):
        _, size = ani.block(data, 16+pos, body)
        spans.append(size)
    # The message-event field follows the insertion point.
    _, event_size = ani.block(data, 16+(0x2ac if staged else 0x29c), body)
    return dict(texture_slots=bindings(data, 16+0x38), path_bytes=spans,
                event_bytes=event_size)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("appearance", type=Path)
    p.add_argument("--sno", type=int, required=True)
    p.add_argument("--hardpoint", required=True)
    args = p.parse_args()
    print(json.dumps(hardpoint(args.appearance.read_bytes(), args.sno, args.hardpoint), indent=2))


if __name__ == "__main__":
    main()
