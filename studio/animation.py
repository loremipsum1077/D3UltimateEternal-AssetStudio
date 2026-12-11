#!/usr/bin/env python3
"""Inspect or edit one native Diablo III 2.7.7 PS4 translation track.

The layout is based on AnimationDefinition.h and the translation decoder in
Animation.cpp. This is deliberately not a general animation or GLB importer.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct


HEADER = 16
LAYOUT = 130
# The Switch's files say 129; their bodies are the same as the PS4's (checked on 300 clips).
LAYOUTS = (129, LAYOUT)
PERM_SIZE = 0x168
CURVE_SIZE = 0x10
MAX_ASSET = 64 * 1024 * 1024


def align(n, width):
    return (n + width - 1) // width * width


def checked_range(data, start, size, end=None):
    if start < 0 or size < 0 or start + size > (len(data) if end is None else end):
        raise ValueError("serialized block lies outside the asset")
    return start


def uint(data, pos, end=None):
    return struct.unpack_from("<I", data, checked_range(data, pos, 4, end))[0]


def block(data, pos, floor=0x38):
    off, size = struct.unpack_from("<II", data, checked_range(data, pos, 8))
    if size and off < floor:
        raise ValueError("serialized block overlaps its parent")
    return checked_range(data, HEADER + off, size), size


def permutation(data, index):
    if len(data) > MAX_ASSET or len(data) < HEADER + 0x38:
        raise ValueError("unexpected animation size")
    if uint(data, 0) != 0xDEADBEEF or uint(data, 4) not in LAYOUTS:
        raise ValueError("expected a native 2.7.7 animation (version 130, or the Switch's 129)")
    offsets, size = block(data, HEADER + 0x18)
    count = uint(data, HEADER + 0x20)
    if not 0 <= index < count or size != count * PERM_SIZE:
        raise ValueError("invalid permutation table or index")
    return offsets + index * PERM_SIZE, offsets + size - HEADER


def describe(data, index):
    p, floor = permutation(data, index)
    bones, frames = uint(data, p + 0x78), uint(data, p + 0xA8)
    names, name_size = block(data, p + 0x7C, floor)
    table, size = block(data, p + 0xAC, floor)
    rate_scale = struct.unpack_from("<f", data, p + 0x48)[0]
    fps = rate_scale * 60.0  # Animation.cpp converts the stored multiplier to Hz.
    if not (1 <= frames <= 0x7FFFFFFF and math.isfinite(fps) and fps > 0):
        raise ValueError("invalid animation timebase")
    if not bones or size != bones * CURVE_SIZE or name_size != bones * 4:
        raise ValueError("unexpected bone name or translation table size")
    if max(names, table) < min(names + name_size, table + size):
        raise ValueError("bone name and translation tables overlap")
    return {
        "sno": uint(data, HEADER),
        "permutation": index,
        "frame_count": frames,
        "frames_per_second": fps,
        "bones": [
            {"index": k, "hash": f"{uint(data, names + k * 4):08x}",
             "translation_bytes": uint(data, table + k * CURVE_SIZE + 4)}
            for k in range(bones)
        ],
    }, table, max(names + name_size, table + size) - HEADER


def key_block(data, pos, floor):
    # Later permutations can legitimately reuse earlier key blocks.
    start, size = block(data, pos, floor)
    if not size:
        return start, size
    table, span = block(data, HEADER + 0x18)
    for p in range(table, table+span, PERM_SIZE):
        for off in (0x7C, 0xAC, 0xC0, 0xD0):
            metadata, n = block(data, p+off, floor)
            if n and max(start, metadata) < min(start+size, metadata+n):
                raise ValueError("key block overlaps animation metadata")
    return start, size


def read_track(data, index, bone):
    info, table, _ = describe(data, index)
    _, floor = permutation(data, index)
    if not 0 <= bone < len(info["bones"]):
        raise ValueError("bone index outside permutation")
    descriptor = table + bone * CURVE_SIZE
    start, size = key_block(data, descriptor, floor)
    if not size:
        raise ValueError("bone has no serialized translation track")
    limit = start + size
    frames = info["frame_count"]
    width = 1 if frames < 256 else 2 if frames < 65536 else 4
    code = {1: "B", 2: "H", 4: "I"}[width]
    count, scalar = struct.unpack_from("<" + code + "B", data,
                                       checked_range(data, start, width + 1, limit))
    if not 1 <= count <= frames or scalar not in (1, 2, 4):
        raise ValueError("invalid translation key count or encoding")
    base_at = align(width + 1, 4)
    frame_at = base_at + 12 if count > 1 else align(width + 1, width)
    base = struct.unpack_from("<3f", data, checked_range(data, start + base_at, 12, limit)) if count > 1 else (0, 0, 0)
    values_at = align(frame_at + width * count, scalar)
    indices = struct.unpack_from(f"<{count}{code}", data,
                                 checked_range(data, start + frame_at, width * count, limit))
    if indices[-1] >= frames or any(a >= b for a, b in zip(indices, indices[1:])):
        raise ValueError("translation frame indices are not ordered or are out of range")
    raw = struct.unpack_from(f"<{count*3}" + {1: "B", 2: "H", 4: "f"}[scalar], data,
                             checked_range(data, start + values_at, count * 3 * scalar, limit))
    values = [tuple(base[j] + (x if scalar == 4 else x / {1: 127, 2: 32767}[scalar] - 1)
                    for j, x in enumerate(raw[k:k+3])) for k in range(0, len(raw), 3)]
    if not all(math.isfinite(x) for xyz in values for x in xyz):
        raise ValueError("non-finite source translation")
    return descriptor, code, indices, values


def encode_track(code, indices, values):
    """Emit full-precision keys with zero base; the native decoder adds that base."""
    count = len(indices)
    width = struct.calcsize("<" + code)
    out = bytearray(struct.pack("<" + code + "B", count, 4))
    if count > 1:
        out.extend(bytes(align(len(out), 4) - len(out) + 12))
    else:
        out.extend(bytes(align(len(out), width) - len(out)))
    out.extend(struct.pack(f"<{count}{code}", *indices))
    out.extend(bytes(align(len(out), 4) - len(out)))
    for xyz in values:
        out.extend(struct.pack("<3f", *xyz))
    return out


def write_track(data, index, bone, indices, values):
    desc, code, _, _ = read_track(data, index, bone)
    max_frame = describe(data, index)[0]["frame_count"]
    if (not indices or len(indices) != len(values) or len(indices) > max_frame
            or any(type(i) is not int or not 0 <= i < max_frame for i in indices)
            or any(a >= b for a, b in zip(indices, indices[1:]))):
        raise ValueError("replacement frame indices must be ordered, unique and within the clip")
    if any(not isinstance(xyz, (list, tuple)) or len(xyz) != 3 or
           any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 10000
               for v in xyz) for xyz in values):
        raise ValueError("replacement keys need finite XYZ values within ±10000 native units")
    replacement = encode_track(code, indices, values)
    out = bytearray(data)
    # A permutation can reuse another descriptor table, not just its keys.
    # Copy the table before changing one entry so the other clip stays intact.
    perm, floor = permutation(data, index)
    table, size = block(data, perm+0xAC, floor)
    perms, perm_size = block(data, HEADER+0x18)
    for p in range(perms, perms+perm_size, PERM_SIZE):
        if p == perm:
            continue
        neighbor, n = block(data,p+0xAC,floor)
        if n and max(table,neighbor) < min(table+size,neighbor+n):
            copy = align(len(out), 8)
            out.extend(bytes(copy-len(out)))
            out.extend(data[table:table+size])
            struct.pack_into("<II",out,perm+0xAC,copy-HEADER,size)
            desc = copy + bone*CURVE_SIZE
            break
    at = align(len(out), 8)
    if at + len(replacement) > MAX_ASSET:
        raise ValueError("output exceeds the animation size limit")
    out.extend(bytes(at - len(out)))
    out.extend(replacement)
    struct.pack_into("<II", out, desc, at - HEADER, len(replacement))
    read_track(out, index, bone)
    return bytes(out)


def translate(data, index, bone, delta):
    if len(delta) != 3 or any(not math.isfinite(x) or abs(x) > 10000 for x in delta):
        raise ValueError("expected three finite offsets within ±10000 native units")
    _, _, indices, values = read_track(data, index, bone)
    return write_track(data, index, bone, indices,
                       [tuple(a + b for a, b in zip(xyz, delta)) for xyz in values])


def track_document(data, index, bone):
    info, _, _ = describe(data, index)
    _, _, frames, values = read_track(data, index, bone)
    return {"version": 1, "sno": info["sno"], "permutation": index,
            "bone": bone, "bone_hash": info["bones"][bone]["hash"],
            "frame_count": info["frame_count"], "frames_per_second": info["frames_per_second"],
            "source_sha256": hashlib.sha256(data).hexdigest(),
            "frames": list(frames), "xyz": [list(v) for v in values]}


def import_track(data, index, bone, document):
    expected = track_document(data, index, bone)
    if not isinstance(document, dict):
        raise ValueError("expected a JSON object exported by --bone")
    for name in expected.keys() - {"frames", "xyz"}:
        if document.get(name) != expected[name]:
            raise ValueError(f"track binding mismatch: {name}")
    indices, values = document.get("frames"), document.get("xyz")
    if not isinstance(indices, list) or not isinstance(values, list):
        raise ValueError("replacement track requires frames and xyz arrays")
    return write_track(data, index, bone, indices, values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--permutation", type=int, default=0)
    parser.add_argument("--bone", type=int)
    edits = parser.add_mutually_exclusive_group()
    edits.add_argument("--translate", type=float, nargs=3, metavar=("X", "Y", "Z"))
    edits.add_argument("--import-track", type=Path, help="edited JSON from a --bone query")
    parser.add_argument("--out", type=Path, help="new file in a disposable test root; never overwritten")
    args = parser.parse_args()
    try:
        if args.input.stat().st_size > MAX_ASSET:
            raise ValueError("input exceeds the animation size limit")
        data = args.input.read_bytes()
        info, _, _ = describe(data, args.permutation)
        if args.bone is not None:
            info = track_document(data, args.permutation, args.bone)
        editing = args.translate is not None or args.import_track is not None
        if editing:
            if args.bone is None or args.out is None:
                raise ValueError("editing requires --bone and --out")
            if args.import_track is not None:
                if args.import_track.stat().st_size > MAX_ASSET:
                    raise ValueError("track JSON exceeds the size limit")
                doc = json.loads(args.import_track.read_text(encoding="utf-8"))
                out = import_track(data, args.permutation, args.bone, doc)
            else:
                out = translate(data, args.permutation, args.bone, args.translate)
            _, _, frames, after = read_track(out, args.permutation, args.bone)
            with args.out.open("xb") as output:
                output.write(out)
            info["written"] = {"frames": frames, "first_xyz": after[0],
                               "output_sha256": hashlib.sha256(out).hexdigest()}
        elif args.out is not None:
            raise ValueError("--out requires --translate or --import-track")
        print(json.dumps(info, indent=2))
    except (ValueError, OSError, OverflowError, struct.error) as exc:
        parser.exit(1, f"animation: {exc}\n")


if __name__ == "__main__":
    main()
